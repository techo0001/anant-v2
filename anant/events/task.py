"""The single entry point for Task document events.

hooks.py points every Task event here. Each handler calls the Anant modules in a fixed order:
team, workflow stage, reviews, checks, then the activity log. Modules that are switched off in
Anant Settings skip themselves.
"""

import frappe
from frappe import _
from frappe.utils import cint, today

from anant.constants import (
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_IN_REVIEW,
	STAGE_NOT_STARTED,
)
from anant.services import activity, checks, levels, quality_marks, reviews, team, workflows
from anant.services.common import deciders_for, full_name
from anant.services.settings import company_settings, get_settings


def _owner_exempt(doc) -> bool:
	"""Templates, file imports and migrate, and tasks copied from a project template
	(they get an owner before work starts) do not need an owner when they are created."""
	return bool(
		doc.get("is_template")
		or _bulk_load()
		# imported rows get their owner from Assigned To afterwards, like tasks made by other apps
		or frappe.flags.in_import
		or doc.get("template_task")
		or doc.flags.get("anant_internal")
		or doc.flags.get("anant_allow_unassigned")
		or doc.flags.get("ignore_mandatory")
	)


def validate(doc, method=None):
	if doc.is_new():
		team.fill_from_owner_field(doc)
		team.fill_from_assignments(doc)
	_check_team_change(doc)
	if doc.is_new():
		if not _owner_exempt(doc) and not team.task_owner(doc):
			frappe.throw(
				_("Assign a Task Owner in the Users tab before creating this task."),
				title=_("Task Owner Required"),
			)
	team.validate(doc)

	wf_map = workflows.get_map(doc.company)
	before = None if doc.is_new() else doc.get_doc_before_save()
	if before is not None:
		_check_protected_fields(doc, before)
		team.remember_leavers(doc, before)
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
	if before is not None and new_state and new_state != old_state and not doc.flags.get("anant_field_sync"):
		# a state set straight on the field (the Kanban board) gets the state's own Task status too
		# (a field sync has set both: an overdue task keeps its Overdue status)
		workflows._apply_state_update(doc, new_state)
	new_stage = workflows.stage_for(doc, wf_map)
	moved = before is not None and (
		old_state != workflows.task_state(doc)
		or before.get("status") != doc.get("status")
		# with no workflow, In progress and Changes needed share the Working status
		or (old_stage or STAGE_NOT_STARTED) != new_stage
	)
	if moved and not doc.flags.get("anant_internal") and not _bulk_load():
		_check_mapped_state(doc, old_state, wf_map)
		_gate(doc, before, old_stage, new_stage, wf_map)
		_check_self_approval(doc, before, old_state)
		_check_one_level(doc, before, wf_map)
	doc.anant_stage = new_stage
	doc.flags.anant_old_stage = old_stage
	doc.flags.anant_old_state = old_state
	quality_marks.freeze_baseline(doc, before)
	quality_marks.stamp(doc, before, old_stage, new_stage)


def _team_key(task) -> list[tuple]:
	return sorted((r.user, r.member_role, round(float(r.share or 0), 2)) for r in (task.get("anant_team") or []) if r.user)


def _template_exempt(doc) -> bool:
	"""Template tasks, and tasks being copied from a project template with no task users yet,
	are not checked. Judged on the saved task, never on what this save sends: otherwise anyone who
	can edit a task could set "template task" in the same save and rewrite its team (audit F-03)."""
	if doc.is_new():
		return bool(doc.get("is_template") or (doc.get("template_task") and not doc.get("anant_team")))
	before = doc.get_doc_before_save()
	return bool(before is not None and before.get("is_template"))


def _check_team_change(doc):
	"""Picking the Task Owner and collaborators takes the "Assign task users" permission. Without it, a
	person who makes a task owns it themselves and cannot change the task users. Anant's own flows
	(hand over, collaboration, Assigned To) and imports are not checked here."""
	from anant.constants import CAN_ASSIGN
	from anant.services.access import has_access

	me = frappe.session.user
	if (
		me == "Administrator"
		or doc.flags.get("anant_internal")
		# a connected app (Techo Solar) names the owner of the tasks it makes (connected_apps.save_task)
		or doc.flags.get("from_connected_app")
		or _bulk_load()
		or _template_exempt(doc)
		or has_access(CAN_ASSIGN, company=doc.get("company"))
	):
		return
	if doc.is_new():
		rows = doc.get("anant_team") or []
		if not rows:
			doc.append("anant_team", {"user": me, "member_role": team.OWNER, "share": 100, "joined_via": "Assigned"})
			return
		if [r.user for r in rows] != [me]:
			frappe.throw(
				_("You can create tasks only for yourself. Contact a project manager to assign another Task Owner or collaborators."),
				frappe.PermissionError,
				title=_("Not Permitted"),
			)
		rows[0].member_role, rows[0].share = team.OWNER, 100
		return
	before = doc.get_doc_before_save()
	if before is not None and _team_key(before) != _team_key(doc):
		frappe.throw(
			_("Only users with the permission to assign users to tasks can change the Task Owner or collaborators. Use Request Collaboration to invite a collaborator."),
			frappe.PermissionError,
			title=_("Not Permitted"),
		)


# Task fields that only Anant's own flows (or a project manager) change. People on a task can edit
# the task through its share, and the standard "read only" only hides a field on the form, so these
# are checked on save. Sites can add their own fields in Anant Settings (Protected task fields).
PROTECTED_FIELDS = (
	"anant_checks_required",
	"anant_review_round",
	"anant_review_via",
	"anant_rework_count",
	# these decide which checks apply to the task: whether it is a template (no team guard), what
	# it waits for (the dependency gate), and whose project and company rules cover it
	"is_template",
	"template_task",
	"depends_on",
	"project",
	"company",
	"anant_former_members",
	# baseline, effort and performance telemetry fields (set by Anant or a project manager)
	"anant_original_end_date",
	"anant_days_early",
	"anant_extension_days_total",
	"anant_owner_hours",
	"anant_wait_hours",
	"anant_effort_ratio",
	"anant_downstream_unblocked",
	"task_weight",
	"expected_time",
)


def protected_fields() -> list[str]:
	from anant.services.reviews import MIRROR_REWORK_FIELDS

	meta = frappe.get_meta("Task")
	fields = [f for f in PROTECTED_FIELDS if meta.has_field(f)] + [f for f in MIRROR_REWORK_FIELDS if meta.has_field(f)]
	extra = get_settings().get("protected_task_fields") or ""
	fields += [line.strip() for line in extra.splitlines() if line.strip() and meta.has_field(line.strip())]
	if get_settings().get("enable_extensions"):
		fields.append("exp_end_date")  # more time goes through a deadline extension request
	return list(dict.fromkeys(fields))


def _check_protected_fields(doc, before):
	"""Block changes to protected Task fields by people who are not project managers."""
	from anant.constants import CAN_DECIDE, CAN_SETUP
	from anant.services.access import has_access

	if (
		frappe.session.user == "Administrator"
		or doc.flags.get("anant_internal")
		# a connected app writes its own record's project and dates (an approved drawing revision's
		# extension of time, for example); it never writes Anant's own fields (connected_apps.KEEP_OUT)
		or doc.flags.get("from_connected_app")
		or frappe.flags.get("anant_extension_in_progress")
		or _bulk_load()
	):
		return
	changed = [f for f in protected_fields() if not _same_value(f, doc.get(f), before.get(f))]
	if (
		"company" in changed
		and "project" not in changed
		and doc.get("project")
		and doc.get("company") == frappe.db.get_value("Project", doc.project, "company")
	):
		changed.remove("company")  # filled in from the task's own project, nobody chose it
	if not changed:
		return
	if has_access(CAN_DECIDE, company=doc.get("company")) or has_access(CAN_SETUP, own_only=True):
		return
	labels = ", ".join(_(frappe.get_meta("Task").get_label(f)) for f in changed)
	frappe.throw(
		_("Only a project manager can change {0} on a task. Submit the relevant request instead, for example Deadline Extension.").format(labels),
		frappe.PermissionError,
		title=_("Not Permitted"),
	)


def _same_value(fieldname: str, a, b) -> bool:
	"""Compare a field the way it is stored: dates as dates, numbers as numbers (a form sends
	strings where the database gives dates and ints)."""
	from frappe.utils import cint, flt, get_datetime

	df = frappe.get_meta("Task").get_field(fieldname)
	kind = df.fieldtype if df else "Data"
	if not a and not b:
		return True
	if kind in ("Table", "Table MultiSelect"):
		return _rows_key(a) == _rows_key(b)
	if kind in ("Date", "Datetime"):
		if not a or not b:
			return False
		return get_datetime(a) == get_datetime(b)
	if kind in ("Int", "Check"):
		return cint(a) == cint(b)
	if kind in ("Float", "Currency", "Percent"):
		return flt(a) == flt(b)
	return str(a or "") == str(b or "")


def _rows_key(rows) -> list:
	"""A child table's contents, ignoring row names and order. Fetched copies (for example the
	subject of a task depended on) follow their link, so they are left out."""
	from frappe.model import no_value_fields

	out = []
	for r in rows or []:
		d = r.as_dict() if hasattr(r, "as_dict") else frappe._dict(r)
		meta = frappe.get_meta(d.get("doctype")) if d.get("doctype") else None
		keys = (
			[f.fieldname for f in meta.fields if f.fieldtype not in no_value_fields and not f.fetch_from]
			if meta
			else [k for k in d if not k.startswith("_") and k not in ("name", "idx", "parent", "parentfield", "parenttype", "doctype")]
		)
		out.append(tuple((k, str(d.get(k) or "")) for k in sorted(keys)))
	return sorted(out)


def _check_mapped_state(doc, old_state, wf_map):
	"""A task cannot move into a workflow state that is not set up in Anant yet: Anant would not
	know whether it is a review, a checks step or a closed state, so its gates could be skipped.
	Tasks already in such a state can still move out of it."""
	new_state = workflows.task_state(doc)
	if not wf_map or not new_state or new_state == old_state:
		return
	if workflows.state_row(doc, wf_map) is None:
		frappe.throw(
			_("Workflow state '{0}' is not configured in Anant. An administrator must set its Status Category in the Workflow Builder before tasks can move to it.").format(new_state),
			title=_("State Not Configured"),
		)


def _check_self_approval(doc, before, old_state):
	"""The workflow checks "Allow Self Approval" only for its own workflow buttons. A state changed on
	the field (the Kanban board, the API) gets the same check here."""
	new_state = workflows.task_state(doc)
	if not new_state or new_state == old_state or not old_state:
		return
	from frappe.model.workflow import get_workflow, has_approval_access, is_transition_condition_satisfied

	user = frappe.session.user
	roles = set(frappe.get_roles(user))
	steps = [
		t
		for t in get_workflow("Task").transitions
		if t.state == old_state and t.next_state == new_state and (user == "Administrator" or t.allowed in roles)
	]
	steps = [t for t in steps if not t.condition or is_transition_condition_satisfied(t, before)]
	if steps and not any(has_approval_access(user, before, t) for t in steps):
		frappe.throw(_("Self-approval is not permitted"), frappe.PermissionError)


def _check_one_level(doc, before, wf_map):
	"""A move out of a review level taken with the standard workflow buttons (or the Kanban board) keeps the
	rule that nobody acts at two levels of one round, as Anant's own Review Queue does."""
	old_row = workflows.state_row(before, wf_map) if wf_map else None
	if old_row is None or not old_row.open_review or not cint(old_row.review_level):
		return
	rnd = levels._round_for(doc.name)
	levels.check_one_level(rnd, old_row, frappe.session.user, frappe.flags.get("anant_acting_for"))


def _gate(doc, before, old_stage, new_stage, wf_map):
	from anant.services import connected_apps, step_rules

	# a field record a connected app syncs: who may move the task doesn't apply, what blocks it does
	from_field = connected_apps.is_field_save(doc, before)
	if not from_field:
		step_rules.check_move(doc, before, old_stage, new_stage)
	leaving_start = (old_stage or STAGE_NOT_STARTED) == STAGE_NOT_STARTED and new_stage not in (
		STAGE_NOT_STARTED,
		STAGE_CANCELLED,
	)
	if leaving_start and not doc.get("is_template"):
		owner = team.task_owner(doc)
		if not from_field and (not owner or not frappe.db.get_value("User", owner, "enabled")):
			frappe.throw(
				_("Assign a Task Owner before starting work on this task."), title=_("Task Owner Required")
			)
		_check_dependencies(doc)
	if new_stage == STAGE_CHANGES and old_stage != STAGE_CHANGES:
		if not (frappe.flags.get("anant_amendment_notes") or reviews.amendment_remarks(doc)):
			frappe.throw(
				_("Reason for amendment is required. Use the return action, or enter Amendment Remarks and save before performing the workflow action."),
				title=_("Reason for Amendment Required"),
			)
	stopper = checks.stopping_check(doc.name)
	if stopper and new_stage != STAGE_CANCELLED:
		frappe.throw(
			_(
				"Stop Work Order in force under safety inspection {0}. A safety re-inspection must be passed first."
			).format(stopper),
			title=_("Work Stopped"),
		)
	if new_stage == STAGE_DONE and old_stage != STAGE_DONE:
		blocking = checks.blocking_checks(doc.name)
		if blocking:
			frappe.throw(
				_("The following inspections must be passed before the task can be completed: {0}").format(", ".join(blocking)),
				title=_("Inspections Pending"),
			)
	old_row = workflows.state_row(before, wf_map)
	reviews.validate_stage_move(doc, old_stage, new_stage, old_row)
	reviews.check_submission_rules(doc, old_stage, new_stage, old_row, wf_map)


def blocked_by(task_names: list[str]) -> dict[str, list[dict]]:
	"""Unfinished predecessors (the standard "Depends on") of each task, in one query."""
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


def dependency_links(task_names: list[str]) -> dict[str, dict]:
	"""Both directions of the standard "Depends on" for each task, in two queries: `waits_for` is every
	task it depends on (finished ones too, marked done), `needed_by` every task that depends on it."""
	out = {name: {"waits_for": [], "needed_by": []} for name in task_names}
	if not task_names:
		return out
	links = frappe.get_all(
		"Task Depends On",
		filters={"parenttype": "Task", "parent": ["in", task_names]},
		fields=["parent", "task"],
	) + frappe.get_all(
		"Task Depends On",
		filters={"parenttype": "Task", "task": ["in", task_names]},
		fields=["parent", "task"],
	)
	names = {n for r in links for n in (r.parent, r.task) if n}
	field = workflows.state_field()
	info = {
		t.name: t
		for t in frappe.get_all(
			"Task",
			filters={"name": ["in", list(names) or [""]]},
			fields=["name", "subject", "status", "anant_stage", *([field] if field else [])],
		)
	}
	seen = set()
	for r in links:
		if (r.parent, r.task) in seen:
			continue
		seen.add((r.parent, r.task))
		for owner, other, key in ((r.parent, r.task, "waits_for"), (r.task, r.parent, "needed_by")):
			t = info.get(other)
			if owner in out and t:
				out[owner][key].append(
					{
						"task": t.name,
						"subject": t.subject,
						"stage": t.anant_stage,
						"state": (t.get(field) if field else None) or t.status,
						"done": t.anant_stage in (STAGE_DONE, STAGE_CANCELLED) or t.status in ("Completed", "Cancelled"),
					}
				)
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
			_("This task depends on {0}, which is not yet completed.").format(
				", ".join(f"{t.subject} ({t.name})" for t in waiting)
			),
			title=_("Blocked by Dependencies"),
		)


def _bulk_load() -> bool:
	"""Fixture sync during migrate or install, and Anant's own v1 import: keep the stage, skip
	logs, checks and alerts. Tasks loaded this way get their task team later from the "bring in
	existing tasks" job.

	A Data Import from the desk is not a bulk load: anyone with Import on Task could otherwise
	complete tasks past failing inspections, change protected fields and teams, and leave no
	activity trace (audit F-04)."""
	return bool(frappe.flags.in_migrate or frappe.flags.in_install or frappe.flags.get("anant_internal_import"))


def after_insert(doc, method=None):
	if _bulk_load():
		return
	team.notify_new_members(doc)
	if doc.anant_stage not in (STAGE_DONE, STAGE_CANCELLED):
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
	team.notify_new_members(doc, before)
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
		if (
			get_settings().enable_reviews
			and doc.anant_stage in (STAGE_IN_PROGRESS, STAGE_NOT_STARTED)
			and reviews.left_review_approved(doc, doc.anant_stage)
		):
			# approved into a state like "Approved": the owner completes it next
			reviews.tell_owner_to_complete(doc)
	if opens_review and not was_review:
		reviews.on_enter_review_state(doc)
	levels.on_state_change(doc, before, old_row, row, wf_map)
	if was_review and not opens_review:
		reviews.release_review_shares(doc)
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
	"""Remove unused planned checks and Anant's share records so the task can be deleted. The
	activity log is kept, with a last line saying who deleted the task: deleting a task must not
	erase the record of what happened on it."""
	activity.log(doc, "Stage change", _("Task {0} ({1}) deleted").format(doc.name, doc.subject))
	frappe.db.delete("Anant Task Share", {"task": doc.name})
	for doctype in ("Anant Quality Inspection", "Anant Safety Inspection"):
		for name in frappe.get_all(
			doctype, filters={"task": doc.name, "status": ["in", ["Planned", "Cancelled"]]}, pluck="name"
		):
			frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
