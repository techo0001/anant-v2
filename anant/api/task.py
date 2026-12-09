"""Endpoints behind the Anant panel on ERPNext's Task form and the action screens.

Every method checks access before it does anything and accepts only the HTTP method it needs.
"""

import frappe
from frappe import _

from anant.constants import (
	CHECK_DOCTYPES,
	DUTY_DECIDE,
	DUTY_MANAGE_QUALITY,
	DUTY_MANAGE_SAFETY,
	DUTY_QUALITY,
	DUTY_REVIEW,
	DUTY_SAFETY,
	DUTY_SETUP,
	MANAGE_CHECK_DUTY,
)
from anant.services import checks, requests, reviews, workflows
from anant.services.common import full_name, get_task
from anant.services.duties import get_user_duties, has_duty, require_access, require_duty
from anant.services.settings import get_settings
from anant.services.team import is_member, task_owner


@frappe.whitelist(methods=["GET"])
def panel(task: str):
	"""Everything the Task form needs to draw Anant's stage track, team, reviews and checks."""
	doc = get_task(task)
	require_access(doc)
	settings = get_settings()
	me = frappe.session.user
	rounds = frappe.get_all(
		"Anant Review Round",
		filters={"task": doc.name},
		fields=[
			"name",
			"round_no",
			"status",
			"submitted_by",
			"submitted_on",
			"submission_notes",
			"reviewer",
			"recommendation",
			"reviewer_notes",
			"decided_by",
			"decision",
			"decided_on",
			"decision_notes",
		],
		order_by="round_no desc",
	)
	for r in rounds:
		r.submitted_by_name = full_name(r.submitted_by)
		r.reviewer_name = full_name(r.reviewer)
		r.decided_by_name = full_name(r.decided_by)
	check_rows = []
	for kind, doctype in CHECK_DOCTYPES.items():
		for c in frappe.get_all(
			doctype,
			filters={"task": doc.name, "status": ["!=", "Cancelled"]},
			fields=[
				"name",
				"template",
				"status",
				"inspector",
				"due_date",
				"checked_on",
				"recheck_of",
				"quality_action",
			]
			+ (["stop_work"] if kind == "Safety" else []),
			order_by="creation asc",
		):
			c.kind = kind
			c.doctype = doctype
			c.inspector_name = full_name(c.inspector)
			c.can_record = c.status == "Open" and checks.can_record(c)
			c.can_manage = checks.can_manage(kind)
			check_rows.append(c)
	team = [
		{
			"user": r.user,
			"name": r.full_name or full_name(r.user),
			"member_role": r.member_role,
			"share": r.share,
			"joined_on": r.joined_on,
			"joined_via": r.joined_via,
			"image": frappe.db.get_value("User", r.user, "user_image"),
		}
		for r in doc.anant_team
	]
	open_requests = {
		"extension": frappe.db.get_value(
			"Anant Deadline Extension",
			{"task": doc.name, "status": "Waiting for approval"},
			["name", "new_end_date", "extra_days", "current_step", "requested_by"],
			as_dict=True,
		),
		"handover": frappe.db.get_value(
			"Anant Handover",
			{"task": doc.name, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
			["name", "handover_type", "to_user", "status", "from_user"],
			as_dict=True,
		),
	}
	wf_map = workflows.get_map(doc.company)
	can_decide = has_duty(DUTY_DECIDE)
	manage = {kind: checks.can_manage(kind) for kind in CHECK_DOCTYPES}
	return {
		"can_decide": can_decide,
		"is_admin": me == "Administrator" or has_duty(DUTY_SETUP),
		"can_manage_checks": manage,
		"stage": doc.anant_stage,
		"workflow_state": workflows.task_state(doc),
		"has_map": bool(wf_map),
		"transitions": workflows.transitions_for(doc),
		"team": team,
		"is_member": is_member(doc, me),
		"is_owner": task_owner(doc) == me,
		"rounds": rounds,
		"checks": check_rows,
		"stopped_by": checks.stopping_check(doc.name),
		"open_requests": open_requests,
		"duties": get_user_duties(),
		"features": {
			k: bool(settings.get(k))
			for k in (
				"enable_reviews",
				"enable_quality_checks",
				"enable_safety_checks",
				"enable_extensions",
				"enable_handover",
				"enable_collaboration",
			)
		},
		"templates": frappe.get_all(
			"Anant Check Template",
			filters={"enabled": 1, "check_type": ["in", [k for k, ok in manage.items() if ok] or [""]]},
			fields=["name", "check_type"],
			order_by="name asc",
		),
		"exit_checklist": [
			line.strip() for line in (settings.exit_checklist or "").splitlines() if line.strip()
		],
	}


@frappe.whitelist(methods=["POST"])
def move(task: str, action: str, notes: str | None = None):
	"""Apply a workflow action. notes are kept on the review round the move opens.

	On a site with no active Task workflow, the action is one of Anant's own steps (Start, Submit
	for Review, Approve, ...) and moves the task's stage and ERPNext status.
	"""
	from frappe.model.workflow import apply_workflow

	doc = get_task(task, "write")
	require_access(doc)
	wf_name = frappe.get_all(
		"Workflow", filters={"document_type": "Task", "is_active": 1}, pluck="name", limit=1
	)
	if wf_name and workflows.broken_conditions(frappe.get_cached_doc("Workflow", wf_name[0])):
		frappe.throw(
			_(
				"The active task workflow '{0}' has steps that read old records which are no longer on "
				"this site, so tasks cannot move. An Anant administrator can fix this in Anant Setup > "
				"Workflows: press 'Make a working copy', map its stages and use it."
			).format(wf_name[0]),
			title=_("Workflow needs a working copy"),
		)
	frappe.flags.anant_submission_notes = notes or None
	try:
		if workflows.state_field():
			apply_workflow({"doctype": "Task", "name": doc.name}, action)
		else:
			step = workflows.no_workflow_step(doc, action)
			workflows.apply_to_stage(doc, step["stage"])
	finally:
		frappe.flags.anant_submission_notes = None
	return {"stage": frappe.db.get_value("Task", doc.name, "anant_stage")}


# ---------------------------------------------------------------- reviews


@frappe.whitelist(methods=["GET"])
def review_queue():
	from anant.services.duties import require_duty

	require_duty(DUTY_REVIEW, DUTY_DECIDE)
	return {
		"rounds": reviews.queue(),
		"can_decide": has_duty(DUTY_DECIDE),
		"can_recommend": has_duty(DUTY_REVIEW),
	}


@frappe.whitelist(methods=["POST"])
def recommend(round_name: str, recommendation: str, notes: str | None = None):
	return reviews.recommend(round_name, recommendation, notes).as_dict()


@frappe.whitelist(methods=["POST"])
def decide(round_name: str, decision: str, notes: str | None = None):
	return reviews.decide(round_name, decision, notes).as_dict()


# ---------------------------------------------------------------- checks


def _check_doctype(kind_or_doctype: str) -> str:
	if kind_or_doctype in CHECK_DOCTYPES:
		return CHECK_DOCTYPES[kind_or_doctype]
	if kind_or_doctype in CHECK_DOCTYPES.values():
		return kind_or_doctype
	frappe.throw(_("Unknown check type."))


@frappe.whitelist(methods=["GET"])
def check_list(kind: str, everyone: int = 0):
	from anant.services.duties import require_duty

	if kind not in CHECK_DOCTYPES:
		frappe.throw(_("Unknown check type."))
	duty = DUTY_QUALITY if kind == "Quality" else DUTY_SAFETY
	require_duty(duty, DUTY_DECIDE, MANAGE_CHECK_DUTY[kind])
	manager = checks.can_manage(kind)
	include_all = bool(int(everyone)) and manager
	out = checks.inspector_list(kind, include_all=include_all, include_planned=manager)
	out["templates"] = frappe.db.count("Anant Check Template", {"check_type": kind, "enabled": 1})
	out["can_manage"] = manager
	out["can_edit_templates"] = bool(frappe.has_permission("Anant Check Template", "create"))
	return out


@frappe.whitelist(methods=["POST"])
def open_check_now(doctype: str, name: str):
	check = checks.open_planned(_check_doctype(doctype), name)
	return {"name": check.name, "inspector": check.inspector, "inspector_name": full_name(check.inspector)}


@frappe.whitelist(methods=["GET"])
def check_detail(doctype: str, name: str):
	doctype = _check_doctype(doctype)
	doc = frappe.get_doc(doctype, name)
	if not (doc.inspector == frappe.session.user or doc.has_permission("read")):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	require_access(frappe.get_doc("Task", doc.task))
	out = doc.as_dict()
	out.inspector_name = full_name(doc.inspector)
	if doc.recheck_of:
		out.previous = frappe.get_doc(doctype, doc.recheck_of).as_dict()
	return out


@frappe.whitelist(methods=["POST"])
def save_check(
	doctype: str, name: str, readings: str | list | None = None, notes: str | None = None, finish: int = 0
):
	doctype = _check_doctype(doctype)
	readings = frappe.parse_json(readings) if isinstance(readings, str) else readings
	return checks.save_readings(doctype, name, readings or [], notes, finish=bool(int(finish))).as_dict()


@frappe.whitelist(methods=["POST"])
def recheck(doctype: str, name: str):
	return checks.create_recheck(_check_doctype(doctype), name).as_dict()


@frappe.whitelist(methods=["POST"])
def corrective_action(doctype: str, name: str):
	qa = checks.raise_corrective_action(_check_doctype(doctype), name)
	return {"name": qa.name}


@frappe.whitelist(methods=["POST"])
def complete_fix(quality_action: str, row_name: str, resolution: str):
	return {"status": checks.complete_resolution(quality_action, row_name, resolution).status}


@frappe.whitelist(methods=["POST"])
def stop_work(name: str, reason: str):
	return checks.stop_work(name, reason).as_dict()


@frappe.whitelist(methods=["POST"])
def add_check(task: str, template: str):
	get_task(task)
	return checks.add_planned(task, template).as_dict()


@frappe.whitelist(methods=["POST"])
def remove_check(doctype: str, name: str):
	return checks.remove_planned(_check_doctype(doctype), name).as_dict()


@frappe.whitelist(methods=["POST"])
def assign_check(doctype: str, name: str, inspector: str, due_date: str | None = None):
	return checks.reassign(_check_doctype(doctype), name, inspector, due_date).as_dict()


@frappe.whitelist(methods=["GET"])
def inspector_options(doctype: str, name: str):
	doctype = _check_doctype(doctype)
	require_duty(DUTY_DECIDE, DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY)
	doc = frappe.get_doc(doctype, name)
	task = get_task(doc.task)
	require_access(task)
	return [{"user": u, "name": full_name(u)} for u in checks.inspector_candidates(doc, task)]


# ---------------------------------------------------------------- requests


@frappe.whitelist(methods=["POST"])
def ask_for_time(task: str, new_end_date: str, reason: str, evidence: str | None = None):
	return requests.request_extension(task, new_end_date, reason, evidence).as_dict()


@frappe.whitelist(methods=["POST"])
def decide_time(name: str, approve: int, notes: str | None = None):
	return requests.decide_extension(name, bool(int(approve)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
def hand_over(
	task: str,
	handover_type: str,
	reason: str,
	to_user: str | None = None,
	checklist: str | list | None = None,
):
	checklist = frappe.parse_json(checklist) if isinstance(checklist, str) else checklist
	return requests.start_handover(task, handover_type, reason, to_user, checklist).as_dict()


@frappe.whitelist(methods=["POST"])
def answer_handover(name: str, accept: int, notes: str | None = None):
	return requests.respond_handover(name, bool(int(accept)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
def decide_handover(name: str, approve: int, notes: str | None = None):
	return requests.decide_handover(name, bool(int(approve)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
def ask_for_help(
	task: str, ask_user: str, reason: str, share_offered: float = 0, department: str | None = None
):
	return requests.ask_for_help(task, ask_user, reason, share_offered, department).as_dict()


@frappe.whitelist(methods=["POST"])
def decide_help(name: str, approve: int, notes: str | None = None):
	return requests.decide_help(name, bool(int(approve)), notes).as_dict()


@frappe.whitelist(methods=["GET"])
def fix_list(quality_action: str):
	"""Open fixes on a corrective action, for the 'Mark fixed' dialog."""
	qa = frappe.get_doc("Quality Action", quality_action)
	qa.check_permission("read")
	if qa.get("anant_task"):
		require_access(frappe.get_doc("Task", qa.anant_task))
	return {
		"name": qa.name,
		"status": qa.status,
		"task": qa.get("anant_task"),
		"rows": [
			{"name": r.name, "problem": r.problem, "status": r.status, "responsible": r.responsible,
			 "responsible_name": full_name(r.responsible), "resolution": r.resolution}
			for r in qa.resolutions
		],
	}


@frappe.whitelist(methods=["POST"])
def answer_help(name: str, accept: int, notes: str | None = None):
	return requests.respond_help(name, bool(int(accept)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
def withdraw(doctype: str, name: str):
	if doctype not in ("Anant Deadline Extension", "Anant Collaboration Request", "Anant Handover"):
		frappe.throw(_("This record cannot be withdrawn."))
	return requests.withdraw(doctype, name).as_dict()


@frappe.whitelist(methods=["GET"])
def approvals():
	"""Only items waiting on the signed-in user, so no duty check is needed here."""
	return requests.approvals_for()
