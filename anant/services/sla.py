"""Service levels: how long reviews, approvals and checks have been waiting, alerts to managers
when they wait too long, and an optional morning summary for each person.

Hours come from Anant Company Settings (24 h for reviews and approvals, 48 h for checks when a
company has no settings). Alerts are sent once per item: each one is written to the Anant
Activity log as an Escalation, and an item with an Escalation already logged is not sent again.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime, time_diff_in_hours, today

from anant.constants import CAN_DECIDE, CHECK_DOCTYPES, MANAGE_CHECK
from anant.services import activity
from anant.services.common import full_name, people_with_access_on

DEFAULT_HOURS = {"review": 24, "approval": 24, "check": 48}
FIELD = {"review": "review_sla_hours", "approval": "approval_sla_hours", "check": "check_sla_hours"}


def _hours_by_company() -> dict:
	cache = getattr(frappe.local, "anant_sla_hours", None)
	if cache is None:
		cache = frappe.local.anant_sla_hours = {
			r.company: r
			for r in frappe.get_all(
				"Anant Company Settings",
				fields=["company", "review_sla_hours", "approval_sla_hours", "check_sla_hours", "enable_morning_digest"],
			)
		}
	return cache


def sla_hours(kind: str, company: str | None) -> int:
	row = _hours_by_company().get(company)
	value = cint(row.get(FIELD[kind])) if row else 0
	return value or DEFAULT_HOURS[kind]


def annotate(rows, kind: str, since_field: str):
	"""Add age_hours, sla_hours and sla_breached to each row (dicts or frappe._dict)."""
	now = now_datetime()
	for r in rows:
		since = r.get(since_field) or r.get("creation")
		if not since:
			continue
		age = max(time_diff_in_hours(now, get_datetime(since)), 0)
		limit = sla_hours(kind, r.get("company"))
		r["age_hours"] = int(age)
		r["sla_hours"] = limit
		r["sla_breached"] = 1 if age > limit else 0
	return rows


# ---------------------------------------------------------------- scheduled jobs


def _already_escalated(doctype: str, name: str) -> bool:
	return bool(
		frappe.db.exists(
			"Anant Activity",
			{"activity_type": "Escalation", "reference_doctype": doctype, "reference_name": name},
		)
	)


def _escalate(task_name: str, doc, users, subject: str, log_subject: str | None = None):
	"""log_subject is what the task's activity shows (the task's users can read it), when it has
	to say less than the managers' alert, for example without the inspector's name."""
	activity.log(task_name, "Escalation", log_subject or subject, reference=doc, user="Administrator")
	activity.notify(users, subject, doc=doc)
	return True


def _late_items(doctype: str, rows, kind: str, since_fields=("creation",)):
	"""Rows over their service level that have not been escalated yet, with their task loaded.
	A row whose task was deleted is skipped, so one orphan does not stop the hourly job."""
	now = now_datetime()
	for r in rows:
		since = next((r.get(f) for f in since_fields if r.get(f)), None)
		if not since or time_diff_in_hours(now, get_datetime(since)) <= sla_hours(kind, r.company):
			continue
		if _already_escalated(doctype, r.name):
			continue
		if not r.task or not frappe.db.exists("Task", r.task):
			continue
		yield r, frappe.get_doc("Task", r.task), frappe.get_doc(doctype, r.name)


def check_breaches():
	"""Hourly: tell managers once about each review, approval or check that is over its service
	level."""
	sent = 0
	for r, task, doc in _late_items(
		"Anant Review Round",
		frappe.get_all(
			"Anant Review Round",
			filters={"status": ["in", ["Waiting for review", "Recommended"]]},
			fields=["name", "task", "task_subject", "company", "submitted_on", "creation"],
		),
		"review",
		("submitted_on", "creation"),
	):
		users = people_with_access_on(task, CAN_DECIDE, exclude=[m.user for m in task.anant_team])
		sent += _escalate(r.task, doc, users, _("Review of {0} is over its service level").format(r.task_subject))
	for doctype, filters, label in (
		("Anant Deadline Extension", {"status": "Waiting for approval"}, _("Request for more time")),
		("Anant Handover", {"status": "Waiting for approval"}, _("Hand over request")),
		("Anant Collaboration Request", {"status": "Waiting for approval"}, _("Collaboration request")),
	):
		rows = frappe.get_all(doctype, filters=filters, fields=["name", "task", "task_subject", "company", "creation"])
		for r, task, doc in _late_items(doctype, rows, "approval"):
			users = people_with_access_on(task, CAN_DECIDE, exclude=[m.user for m in task.anant_team])
			sent += _escalate(
				r.task, doc, users, _("{0} on {1} is over its service level").format(label, r.task_subject)
			)
	for kind, doctype in CHECK_DOCTYPES.items():
		rows = frappe.get_all(
			doctype,
			filters={"status": "Open"},
			fields=["name", "task", "task_subject", "company", "opened_on", "creation", "inspector"],
		)
		for r, task, doc in _late_items(doctype, rows, "check", ("opened_on", "creation")):
			team = [m.user for m in task.anant_team]
			users = people_with_access_on(task, MANAGE_CHECK[kind], exclude=team) + people_with_access_on(
				task, CAN_DECIDE, exclude=team
			)
			sent += _escalate(
				r.task,
				doc,
				users,
				_("{0} inspection on {1} ({2}) is over its service level").format(
					_(kind), r.task_subject, full_name(r.inspector) or _("no one assigned")
				),
				log_subject=_("{0} inspection on {1} is over its service level").format(_(kind), r.task_subject),
			)
	return sent


def _digest_companies() -> set:
	return {c for c, row in _hours_by_company().items() if cint(row.get("enable_morning_digest"))}


def digest_for(user: str, companies: set) -> dict:
	"""What the morning summary tells one person, counted only in companies that ask for it."""
	from anant.constants import CLOSED_STAGES
	from anant.services.requests import approvals_for
	from anant.services.reviews import queue

	prev_user = frappe.session.user
	frappe.set_user(user)
	try:
		mine = frappe.get_all(
			"Anant Task Member", filters={"parenttype": "Task", "user": user}, pluck="parent"
		)
		tasks = frappe.get_all(
			"Task",
			filters={"name": ["in", mine or [""]], "company": ["in", list(companies) or [""]]},
			fields=["name", "exp_end_date", "anant_stage"],
		)
		open_tasks = [t for t in tasks if t.anant_stage not in CLOSED_STAGES and t.exp_end_date]
		due_today = [t for t in open_tasks if str(t.exp_end_date)[:10] == today()]
		late = [t for t in open_tasks if str(t.exp_end_date)[:10] < today()]
		# queue() returns at once for people with no review permission
		reviews = [r for r in queue(user) if r.company in companies]
		approvals = [a for a in approvals_for(user) if a.get("actionable") and a.get("company") in companies]
	finally:
		frappe.set_user(prev_user)
	return {"due_today": len(due_today), "late": len(late), "reviews": len(reviews), "approvals": len(approvals)}


def send_morning_digest():
	"""Daily: one summary notification per active person, for companies that switch it on."""
	companies = _digest_companies()
	if not companies:
		return 0
	sent = 0
	day = today()
	users = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]}, pluck="name")
	for user in users:
		if frappe.db.exists(
			"Anant Activity", {"activity_type": "Digest", "user": user, "on": [">=", day + " 00:00:00"]}
		):
			continue
		counts = digest_for(user, companies)
		if not any(counts.values()):
			continue
		subject = _("Good morning. Due today: {0}. Late: {1}. Reviews waiting: {2}. Approvals waiting: {3}.").format(
			counts["due_today"], counts["late"], counts["reviews"], counts["approvals"]
		)
		activity.log(None, "Digest", subject, user=user)
		activity.notify(user, subject, doctype="Page", name="anant-my-work")
		sent += 1
	return sent
