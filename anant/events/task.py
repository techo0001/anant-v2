"""The single entry point for Task document events.

hooks.py points every Task event here. Each handler calls the Anant modules in a fixed order:
team, workflow stage, reviews, checks, then the activity log. Modules that are switched off in
Anant Settings skip themselves.
"""

import frappe
from frappe import _
from frappe.utils import today

from anant.constants import (
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_REVIEW,
	STAGE_NOT_STARTED,
)
from anant.services import activity, checks, levels, reviews, team, workflows
from anant.services.common import deciders_for, full_name
from anant.services.settings import company_settings, get_settings


def _owner_exempt(doc) -> bool:
	"""Templates, file imports and migrate, and tasks ERPNext copies from a project template
	(they get an owner before work starts) do not need an owner when they are created."""
	return bool(doc.get("is_template") or _bulk_load() or doc.get("template_task") or doc.flags.get("anant_internal"))


def validate(doc, method=None):
	if doc.is_new():
		team.fill_from_assignments(doc)
	_check_team_change(doc)
	if doc.is_new():
		if not _owner_exempt(doc) and not team.task_owner(doc):
			frappe.throw(
				_("Assign a Task Owner in the Users tab before creating this task."),
				title=_("Task Owner needed"),
			)
	team.validate(doc)

	wf_map = workflows.get_map(doc.company)
	before = None if doc.is_new() else doc.get_doc_before_save()
	old_stage = before.get("anant_stage") if before else None
	old_state = workflows.task_state(before)
	if (
		before is not None
		and doc.get("anant_stage")
		and doc.anant_stage != old_stage
		and workflows.task_state(doc) == old_state
		and doc.status == before.status
	):
		# the Stage was set directly, e.g. a card dragged on the Kanban board
		workflows.apply_requested_stage(doc, before, doc.anant_stage)
	new_state = workflows.task_state(doc)
	if before is not None and new_state and new_state != old_state:
		# a state set straight on the field (the Kanban board) gets the state's own Task status too
		workflows._apply_state_update(doc, new_state)
	new_stage = workflows.stage_for(doc, wf_map)
	moved = before is not None and (
		old_state != workflows.task_state(doc)
		or before.get("status") != doc.get("status")
		# with no workflow, In progress and Changes needed share the Working status
		or (old_stage or STAGE_NOT_STARTED) != new_stage
	)
	if moved and not doc.flags.get("anant_internal") and not _bulk_load():
		_gate(doc, before, old_stage, new_stage, wf_map)
	doc.anant_stage = new_stage
	doc.flags.anant_old_stage = old_stage
	doc.flags.anant_old_state = old_state


def _team_key(task) -> list[tuple]:
	return sorted((r.user, r.member_role, round(float(r.share or 0), 2)) for r in (task.get("anant_team") or []) if r.user)


def _check_team_change(doc):
	"""Picking the Task Owner and collaborators takes the "Assign task users" duty. Without it, a
	person who makes a task owns it themselves and cannot change the task users. Anant's own flows
	(hand over, collaboration, Assigned To) and imports are not checked here."""
	from anant.constants import DUTY_ASSIGN
	from anant.services.duties import has_duty

	me = frappe.session.user
	if (
		me == "Administrator"
		or doc.flags.get("anant_internal")
		or _bulk_load()
		or doc.get("is_template")
		or doc.get("template_task")
		or has_duty(DUTY_ASSIGN)
	):
		return
	if doc.is_new():
		rows = doc.get("anant_team") or []
		if not rows:
			doc.append("anant_team", {"user": me, "member_role": team.OWNER, "share": 100, "joined_via": "Assigned"})
			return
		if [r.user for r in rows] != [me]:
			frappe.throw(
				_("You can make tasks for yourself only. Ask a project manager to add a Task Owner or collaborators."),
				frappe.PermissionError,
				title=_("Not allowed"),
			)
		rows[0].member_role, rows[0].share = team.OWNER, 100
		return
	before = doc.get_doc_before_save()
	if before is not None and _team_key(before) != _team_key(doc):
		frappe.throw(
			_("Only people with the Assign task users duty can change the Task Owner or collaborators. Use Request collaboration to ask someone to join."),
			frappe.PermissionError,
			title=_("Not allowed"),
		)


def _gate(doc, before, old_stage, new_stage, wf_map):
	from anant.services import step_rules

	step_rules.check_move(doc, before, old_stage, new_stage)
	leaving_start = (old_stage or STAGE_NOT_STARTED) == STAGE_NOT_STARTED and new_stage not in (
		STAGE_NOT_STARTED,
		STAGE_CANCELLED,
	)
	if leaving_start and not doc.get("is_template"):
		owner = team.task_owner(doc)
		if not owner or not frappe.db.get_value("User", owner, "enabled"):
			frappe.throw(
				_("Assign a Task Owner before starting work on this task."), title=_("Task Owner needed")
			)
		_check_dependencies(doc)
	if new_stage == STAGE_CHANGES and old_stage != STAGE_CHANGES:
		if not (frappe.flags.get("anant_amendment_notes") or reviews.amendment_remarks(doc)):
			frappe.throw(
				_("Please enter the reason for amendment. Use the Send back button, or fill in Amendment Remarks and save before you use the workflow action."),
				title=_("Reason for amendment needed"),
			)
	stopper = checks.stopping_check(doc.name)
	if stopper and new_stage != STAGE_CANCELLED:
		frappe.throw(
			_(
				"Work on this task is stopped by safety check {0}. A safety re-check has to pass first."
			).format(stopper),
			title=_("Work stopped"),
		)
	if new_stage == STAGE_DONE and old_stage != STAGE_DONE:
		blocking = checks.blocking_checks(doc.name)
		if blocking:
			frappe.throw(
				_("These checks have to pass before the task is done: {0}").format(", ".join(blocking)),
				title=_("Checks not passed"),
			)
	old_row = workflows.state_row(before, wf_map)
	reviews.validate_stage_move(doc, old_stage, new_stage, old_row)


def blocked_by(task_names: list[str]) -> dict[str, list[dict]]:
	"""Unfinished predecessors (ERPNext "Depends on") of each task, in one query."""
	out = {name: [] for name in task_names}
	if not task_names:
		return out
	rows = frappe.get_all(
		"Task Depends On",
		filters={"parenttype": "Task", "parent": ["in", task_names]},
		fields=["parent", "task"],
	)
	preds = {r.task for r in rows if r.task}
	info = {
		t.name: t
		for t in frappe.get_all(
			"Task",
			filters={"name": ["in", list(preds) or [""]]},
			fields=["name", "subject", "status", "anant_stage"],
		)
	}
	for r in rows:
		t = info.get(r.task)
		if t and t.anant_stage not in (STAGE_DONE, STAGE_CANCELLED) and t.status not in ("Completed", "Cancelled"):
			out[r.parent].append({"task": t.name, "subject": t.subject, "stage": t.anant_stage})
	return out


def _check_dependencies(doc):
	"""With "Block start until dependencies are done" on, a task cannot start while a task it
	depends on is unfinished."""
	cs = company_settings(doc.get("company"))
	if not (cs and cs.get("block_start_on_dependencies")):
		return
	preds = [d.task for d in (doc.get("depends_on") or []) if d.task]
	if not preds:
		return
	waiting = [
		t
		for t in frappe.get_all(
			"Task", filters={"name": ["in", preds]}, fields=["name", "subject", "status", "anant_stage"]
		)
		if t.anant_stage not in (STAGE_DONE, STAGE_CANCELLED) and t.status not in ("Completed", "Cancelled")
	]
	if waiting:
		frappe.throw(
			_("This task depends on {0}, which is not done yet.").format(
				", ".join(f"{t.subject} ({t.name})" for t in waiting)
			),
			title=_("Blocked by other tasks"),
		)


def _bulk_load() -> bool:
	"""Fixture sync and file imports during migrate: keep the stage, skip logs, checks and alerts.

	Tasks loaded this way get their task team later from the "bring in existing tasks" job.
	"""
	return bool(frappe.flags.in_import or frappe.flags.in_migrate or frappe.flags.in_install)


def after_insert(doc, method=None):
	if _bulk_load():
		return
	checks.plan_from_rules(doc)
	activity.log(
		doc,
		"Stage change",
		_("Task created"),
		to_stage=doc.anant_stage,
		workflow_state=workflows.task_display_state(doc),
	)


def on_update(doc, method=None):
	if _bulk_load():
		return
	team.sync_shares(doc)
	old_stage = doc.flags.get("anant_old_stage")
	old_state = doc.flags.get("anant_old_state")
	before = doc.get_doc_before_save()
	if before is None:
		return  # new task: after_insert handled it
	if old_stage == doc.anant_stage and old_state == workflows.task_state(doc):
		return
	wf_map = workflows.get_map(doc.company)
	row = workflows.state_row(doc, wf_map)
	old_row = workflows.state_row(before, wf_map)

	activity.log(
		doc,
		"Stage change",
		_("{0} moved the task to {1}").format(full_name(frappe.session.user), workflows.task_display_state(doc)),
		from_stage=old_stage,
		to_stage=doc.anant_stage,
		from_workflow_state=old_state or workflows.task_display_state(before),
		workflow_state=workflows.task_display_state(doc),
	)

	if doc.anant_stage == STAGE_CHANGES and old_stage != STAGE_CHANGES:
		reviews.increment_rework_count(doc)
	elif doc.anant_stage == STAGE_IN_REVIEW and old_stage != STAGE_IN_REVIEW:
		reviews.clear_amendment_remarks(doc)

	opens_review = row.open_review if row else doc.anant_stage == STAGE_IN_REVIEW
	was_review = old_row.open_review if old_row else old_stage == STAGE_IN_REVIEW
	if was_review and not opens_review:
		reviews.on_leave_review_state(doc, doc.anant_stage)
	if opens_review and not was_review:
		reviews.on_enter_review_state(doc)
	levels.on_state_change(doc, before, old_row, row, wf_map)
	if row and row.checks_must_pass:
		checks.on_enter_checks_state(doc)
	elif (
		doc.anant_stage == STAGE_IN_REVIEW
		and old_stage != STAGE_IN_REVIEW
		and not (wf_map and any(r.checks_must_pass for r in wf_map.states))
	):
		# no workflow, or a workflow with no checks step: planned checks open when the work is
		# put up for review (and still have to pass before the task is done)
		checks.on_enter_checks_state(doc)
	if row and row.start_timer and not doc.get("act_start_date"):
		frappe.db.set_value("Task", doc.name, "act_start_date", today(), update_modified=False)
	if (row and row.notify_manager) or (not row and get_settings().notify_manager_on_stage_change):
		activity.notify(
			deciders_for(doc, team.team_users(doc)),
			_("{0} is now {1}").format(doc.subject, workflows.task_display_state(doc)),
			doc=doc,
		)


def on_trash(doc, method=None):
	"""Remove Anant's own log and unused planned checks so the task can be deleted."""
	frappe.db.delete("Anant Activity", {"task": doc.name})
	for doctype in ("Anant Quality Check", "Anant Safety Check"):
		for name in frappe.get_all(
			doctype, filters={"task": doc.name, "status": ["in", ["Planned", "Cancelled"]]}, pluck="name"
		):
			frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
