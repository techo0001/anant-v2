"""The single entry point for Task document events.

hooks.py points every Task event here. Each handler calls the Anant modules in a fixed order:
team, workflow stage, reviews, checks, then the activity log. Modules that are switched off in
Anant Settings skip themselves.
"""

import frappe
from frappe import _
from frappe.utils import today

from anant.constants import STAGE_CANCELLED, STAGE_DONE, STAGE_IN_REVIEW
from anant.services import activity, checks, reviews, team, workflows
from anant.services.common import deciders_for, full_name
from anant.services.settings import get_settings


def validate(doc, method=None):
	if doc.is_new():
		team.fill_from_assignments(doc)
		if not doc.get("anant_task_size"):
			doc.anant_task_size = get_settings().default_task_size or "Standard"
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
	new_stage = workflows.stage_for(doc, wf_map)
	moved = before is not None and (
		old_state != workflows.task_state(doc) or before.get("status") != doc.get("status")
	)
	if moved and not doc.flags.get("anant_internal") and not _bulk_load():
		_gate(doc, before, old_stage, new_stage, wf_map)
	doc.anant_stage = new_stage
	doc.flags.anant_old_stage = old_stage
	doc.flags.anant_old_state = old_state


def _gate(doc, before, old_stage, new_stage, wf_map):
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
		workflow_state=workflows.task_state(doc),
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
		_("{0} moved the task to {1}").format(
			full_name(frappe.session.user), workflows.task_state(doc) or _(doc.anant_stage)
		),
		from_stage=old_stage,
		to_stage=doc.anant_stage,
		workflow_state=workflows.task_state(doc),
	)

	opens_review = row.open_review if row else doc.anant_stage == STAGE_IN_REVIEW
	was_review = old_row.open_review if old_row else old_stage == STAGE_IN_REVIEW
	if was_review and not opens_review:
		reviews.on_leave_review_state(doc, doc.anant_stage)
	if opens_review and not was_review:
		reviews.on_enter_review_state(doc)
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
			_("{0} is now {1}").format(doc.subject, _(doc.anant_stage)),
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
