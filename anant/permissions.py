"""Row-level access to Anant's own records in Desk and the REST API.

Role permissions let people read Anant's records (checks, review rounds, requests). Without a
limit, anyone with Anant Team Member could list every hand over reason or review note on the
site. These hooks narrow that: people who run Anant (project managers, administrators, report
viewers, and reviewers or inspectors for their own kind of record) see everything they already
could; everyone else sees only records of tasks they are on or that are shared with them, and
records that name them.

Anant's own screens read with frappe.get_all and check duties themselves, so they are not
affected.
"""

import frappe

from anant.constants import (
	DUTY_DECIDE,
	DUTY_MANAGE_QUALITY,
	DUTY_MANAGE_SAFETY,
	DUTY_QUALITY,
	DUTY_REPORTS,
	DUTY_REVIEW,
	DUTY_SAFETY,
	DUTY_SETUP,
)

ADMIN_ROLES = {"System Manager", "Anant Administrator"}
SEE_ALL = (DUTY_DECIDE, DUTY_SETUP, DUTY_REPORTS)

# For each doctype: the duties that see every record, and the fields that name the people a
# record belongs to.
RULES = {
	"Anant Quality Inspection": ((DUTY_QUALITY, DUTY_MANAGE_QUALITY), ("inspector",)),
	"Anant Safety Inspection": ((DUTY_SAFETY, DUTY_MANAGE_SAFETY), ("inspector", "stopped_by")),
	"Anant Review Round": ((DUTY_REVIEW,), ("submitted_by", "reviewer", "decided_by")),
	"Anant Deadline Extension": ((), ("requested_by",)),
	"Anant Handover": ((), ("from_user", "to_user", "decided_by")),
	"Anant Collaboration Request": ((), ("requested_by", "ask_user", "approved_by")),
	# who did each thing is a level 1 field (blind audit hides inspectors from the task's people)
	"Anant Activity": ((), ("user",)),
}


def _sees_all(doctype: str, user: str) -> bool:
	from anant.services.duties import get_user_duties

	if user == "Administrator" or ADMIN_ROLES & set(frappe.get_roles(user)):
		return True
	duties = set(get_user_duties(user))
	return bool(duties.intersection(SEE_ALL + RULES[doctype][0]))


def _query(doctype: str, user: str | None = None) -> str:
	user = user or frappe.session.user
	if _sees_all(doctype, user):
		return ""
	u = frappe.db.escape(user)
	table = f"`tab{doctype}`"
	parts = [
		f"{table}.`task` in (select `parent` from `tabAnant Task Member` where `parenttype` = 'Task' and `user` = {u})",
		f"{table}.`task` in (select `share_name` from `tabDocShare` where `share_doctype` = 'Task' and `user` = {u})",
	]
	parts += [f"{table}.`{field}` = {u}" for field in RULES[doctype][1]]
	return "(" + " or ".join(parts) + ")"


def _allowed(doc, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if _sees_all(doc.doctype, user):
		return True
	if any(doc.get(field) == user for field in RULES[doc.doctype][1]):
		return True
	task = doc.get("task")
	if not task:
		return False
	from anant.services.team import is_member

	return is_member(task, user) or bool(
		frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task, "user": user})
	)


# Hooks: Frappe calls has_permission with (doc, ptype, user, debug) and needs True to allow
# (a hook can only take away access the role permissions give, never add it).


def has_permission(doc, ptype=None, user=None, debug=False) -> bool:
	if doc.doctype not in RULES:
		return True
	return _allowed(doc, user)


def quality_check_query(user=None):
	return _query("Anant Quality Inspection", user)


def safety_check_query(user=None):
	return _query("Anant Safety Inspection", user)


def review_round_query(user=None):
	return _query("Anant Review Round", user)


def extension_query(user=None):
	return _query("Anant Deadline Extension", user)


def handover_query(user=None):
	return _query("Anant Handover", user)


def collaboration_query(user=None):
	return _query("Anant Collaboration Request", user)


def activity_query(user=None):
	return _query("Anant Activity", user)
