"""Reviews: the owner submits, a reviewer recommends, the project manager decides.

A round opens when the task enters a workflow state ticked "Open a review round". The manager's
decision moves the task on through the workflow. If someone uses the standard workflow buttons
instead, the open round is closed with the same decision, so both paths stay in step.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from anant.constants import (
	CAN_DECIDE,
	CAN_REVIEW,
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_IN_REVIEW,
	STAGE_NOT_STARTED,
)
from anant.services import activity, workflows
from anant.services.access import (
	acting_for,
	check_delegation,
	clears_acting_for,
	has_access,
	own_roles,
	require_access,
	require_any_access,
	user_can_access_project,
)
from anant.services.common import deciders_for, full_name, not_on_own_task, people_with_access_on
from anant.services.settings import feature_on
from anant.services.team import team_users

OPEN = ("Waiting for review", "Recommended")

# Sites with the project_management app already have a "Manager Remarks" field on Task (shown as
# "Amendment Remarks" once Anant is installed). Other sites get Anant's own field.
SITE_REMARKS_FIELD = "custom_manager_remarks"
ANANT_REMARKS_FIELD = "anant_amendment_remarks"
# Rework counters other apps keep on Task; Anant keeps them in step with its own.
MIRROR_REWORK_FIELDS = ("custom_rework_count", "custom_reopen_count", "rework_count")


def _remarks_field() -> str:
	meta = frappe.get_meta("Task")
	return SITE_REMARKS_FIELD if meta.has_field(SITE_REMARKS_FIELD) else ANANT_REMARKS_FIELD


def amendment_remarks(task) -> str:
	return (task.get(_remarks_field()) or "").strip()


def write_amendment_remarks(task, notes: str):
	"""Store the reason for amendment on the Task before the move, so every validator on the save
	(Anant's own gate and other apps' checks) already sees it."""
	notes = (notes or "").strip()
	if not notes:
		frappe.throw(_("Reason for amendment is required."))
	field = _remarks_field()
	if frappe.get_meta("Task").has_field(field):
		frappe.db.set_value("Task", task.name, field, notes, update_modified=False)
		task.set(field, notes)
	frappe.flags.anant_amendment_notes = notes


def clear_amendment_remarks(task):
	"""Work put up for review again starts with empty remarks, so the next send back needs a
	fresh reason."""
	field = _remarks_field()
	if frappe.get_meta("Task").has_field(field) and task.get(field):
		frappe.db.set_value("Task", task.name, field, None, update_modified=False)
		task.set(field, None)


def rework_fields() -> list[str]:
	meta = frappe.get_meta("Task")
	return ["anant_rework_count"] + [f for f in MIRROR_REWORK_FIELDS if meta.has_field(f)]


def increment_rework_count(task):
	"""One more amendment on this task. Called once per move into Changes needed."""
	values = {}
	current = frappe.db.get_value("Task", task.name, rework_fields(), as_dict=True, for_update=True) or {}
	for field in rework_fields():
		values[field] = cint(current.get(field)) + 1
	frappe.db.set_value("Task", task.name, values, update_modified=False)
	for field, value in values.items():
		task.set(field, value)
	return values["anant_rework_count"]


def open_round(task_name: str) -> str | None:
	return frappe.db.get_value(
		"Anant Review Round", {"task": task_name, "status": ["in", OPEN]}, "name", order_by="round_no desc"
	)


def on_enter_review_state(task):
	"""Called from the Task dispatcher when the task enters a state with open_review ticked."""
	if not feature_on("enable_reviews"):
		return None
	# lock the task row so two saves at once cannot open two rounds with the same number
	current = frappe.db.get_value("Task", task.name, "anant_review_round", for_update=True)
	if open_round(task.name):
		return None
	round_no = cint(current) + 1
	rnd = frappe.get_doc(
		{
			"doctype": "Anant Review Round",
			"task": task.name,
			"round_no": round_no,
			"status": "Waiting for review",
			"submitted_by": frappe.session.user,
			"submitted_on": now_datetime(),
			"submission_notes": frappe.flags.get("anant_submission_notes"),
		}
	)
	rnd.insert(ignore_permissions=True)
	frappe.db.set_value("Task", task.name, "anant_review_round", round_no, update_modified=False)
	task.anant_review_round = round_no
	activity.log(task, "Review", _("Review round {0} opened").format(round_no), reference=rnd)
	from anant.services.team import involved_users

	exclude = involved_users(task)  # people on the task now, or who left it
	from anant.services import levels

	if levels.is_multi(workflows.get_map(task.get("company"))):
		return rnd  # the levels module tells the people at the first level
	reviewers = people_with_access_on(task, CAN_REVIEW, exclude)
	from anant.services.team import share_read

	for user in reviewers:
		share_read(task.name, user, "Review", rnd)  # so "Open task" works from the Review Queue
	activity.notify(
		reviewers,
		_("{0} is ready for review").format(task.subject),
		doc=task,
	)
	return rnd


def validate_stage_move(task, old_stage: str, new_stage: str, old_row):
	"""Run in Task.validate: block approving your own work, and decisions without the permission."""
	was_review = old_row.open_review if old_row else old_stage == STAGE_IN_REVIEW
	if not feature_on("enable_reviews") or not was_review:
		return
	new_row = workflows.state_row(task)
	stays_review = new_row.open_review if new_row else new_stage == STAGE_IN_REVIEW
	if stays_review or new_stage == STAGE_CANCELLED or not open_round(task.name):
		return
	if frappe.flags.get("anant_decision_in_progress"):
		return
	from anant.services import levels

	wf_map = workflows.get_map(task.get("company"))
	if (
		old_row is not None
		and cint(old_row.get("review_level"))
		and levels.is_multi(wf_map)
		and not levels.is_final(old_row, wf_map)
		and new_stage == STAGE_CHANGES
	):
		return  # a reviewer at an earlier level may send work back when the workflow lets them
	from anant.services.access import acting_for_workflow_roles, can_act_on

	not_on_own_task(task, "decide on")
	new_state = workflows.task_state(task)
	if old_row is not None and new_state and wf_map:
		# with a workflow, its own roles say who may take the task out of review
		wf = frappe.get_cached_doc("Workflow", wf_map.workflow)
		roles = {t.allowed for t in wf.transitions if t.state == old_row.workflow_state and t.next_state == new_state}
		me = frappe.session.user
		own_match = bool(roles & own_roles(me))
		boss = None if (me == "Administrator" or own_match) else acting_for_workflow_roles(roles, task.get("company"), me)
		allowed = me == "Administrator" or (bool(roles) and (own_match or bool(boss)))
		if not allowed:
			frappe.throw(
				_("Only {0} can move this task out of {1}.").format(", ".join(sorted(roles)) or _("the approver"), old_row.workflow_state),
				frappe.PermissionError,
			)
		rnd_name = open_round(task.name)
		if rnd_name and me != "Administrator" and cint(old_row.get("review_level")):
			levels.check_one_level(frappe.get_doc("Anant Review Round", rnd_name), old_row, me, boss)
		return
	if not can_act_on(task, CAN_DECIDE):
		frappe.throw(_("Only a project manager can decide on a submitted task."), frappe.PermissionError)


def check_submission_rules(task, old_stage: str, new_stage: str, old_row, wf_map=None):
	"""Run in Task.validate: a task entering review is checked against the Anant Rule for Review
	(review rounds, time between submissions, attachment)."""
	if not feature_on("enable_reviews"):
		return
	new_row = workflows.state_row(task, wf_map)
	opens = new_row.open_review if new_row else new_stage == STAGE_IN_REVIEW
	was = old_row.open_review if old_row else old_stage == STAGE_IN_REVIEW
	if opens and not was:
		from anant.services import rules

		rules.check_review_submission(task)


def release_review_shares(task):
	"""Once the task has left review (approved, sent back, withdrawn), the read shares its rounds
	gave reviewers, and anyone covering for them, outside the team are taken back (audit F-07).
	This runs after the move, because the reviewer needs the task to take the step itself."""
	if open_round(task.name):
		return
	from anant.services.team import release

	release(task.name, "Review")


def on_leave_review_state(task, new_stage: str):
	"""Close the open round to match a move made with the standard workflow buttons."""
	if frappe.flags.get("anant_decision_in_progress"):
		return
	name = open_round(task.name)
	if not name:
		return
	rnd = frappe.get_doc("Anant Review Round", name)
	if new_stage == STAGE_CANCELLED:
		rnd.status = "Withdrawn"
		rnd.save(ignore_permissions=True)
	elif not left_review_approved(task, new_stage):
		notes = frappe.flags.get("anant_amendment_notes") or amendment_remarks(task)
		_set_decision(rnd, "Sent back", notes or _("Returned for amendment through the workflow"))
	else:
		_set_decision(rnd, "Approved", _("Approved through the workflow"))


def left_review_approved(task, new_stage: str) -> bool:
	"""Whether leaving review into the task's new state means the work was approved. Changes
	needed is sent back. A working state is sent back too, unless it can only be reached through a
	review or check (an "Approved" state before Completed): that one is approved."""
	if new_stage == STAGE_CHANGES:
		return False
	if new_stage not in (STAGE_IN_PROGRESS, STAGE_NOT_STARTED):
		return True
	state = workflows.task_state(task)
	wf_map = workflows.get_map(task.get("company"))
	if not state or not wf_map:
		return False
	wf = frappe.get_cached_doc("Workflow", wf_map.workflow)
	return state in workflows.gated_states(wf, wf_map)


def tell_owner_to_complete(task):
	"""After the final approval moved the task to a working state that only review reaches (an
	"Approved" state before Completed): the approver is told the Task Owner completes it next, and the
	owner is told it is theirs to complete."""
	from anant.services.team import task_owner

	owner = task_owner(task)
	if not owner:
		return
	me = frappe.session.user
	if me != owner:
		frappe.msgprint(
			_("Approved. The Task Owner, {0}, can now complete the task.").format(full_name(owner)),
			title=_("Next Step: Completion by Task Owner"),
			indicator="green",
		)
	activity.notify(owner, _("{0} approved {1}. The task can now be completed.").format(full_name(me), task.subject), doc=task)


@clears_acting_for
def recommend(round_name: str, recommendation: str, notes: str | None = None):
	require_any_access(CAN_REVIEW, CAN_DECIDE)
	if recommendation not in ("Approve", "Changes needed"):
		frappe.throw(_("Select Approve or Amendment Required."))
	rnd = _lock_round(round_name)
	if rnd.status not in OPEN:
		frappe.throw(_("This review round is already closed."))
	task = frappe.get_doc("Task", rnd.task)
	require_access(task)
	not_on_own_task(task, "review")
	check_delegation(task, CAN_REVIEW, CAN_DECIDE)
	if recommendation == "Changes needed" and not (notes or "").strip():
		frappe.throw(_("Specify the amendments required."))
	from anant.services import levels

	wf_map = workflows.get_map(task.get("company"))
	row = levels.level_row(task, wf_map)
	if row is not None and levels.is_multi(wf_map) and not levels.is_final(row, wf_map):
		# an earlier level: the recommendation is the workflow step that passes the task on
		steps = levels.actions_for(task, wf_map)
		want_reason = recommendation == "Changes needed"
		step = next(
			(t for t in steps if t["stage"] == STAGE_IN_REVIEW and bool(t.get("needs_reason")) == want_reason),
			None,
		) or next((t for t in steps if t["stage"] == STAGE_IN_REVIEW), None)
		if step:
			return levels.act(round_name, step["action"], notes)
	rnd.reviewer = frappe.session.user
	rnd.recommendation = recommendation
	rnd.reviewer_notes = notes
	rnd.recommended_on = now_datetime()
	rnd.status = "Recommended"
	rnd.save(ignore_permissions=True)
	activity.log(
		task,
		"Review",
		_("Recommendation by {0}: {1}").format(full_name(frappe.session.user), _(recommendation)),
		reference=rnd,
	)
	activity.notify(
		deciders_for(task, team_users(task)),
		_("Review recommendation on {0}: {1}").format(task.subject, _(recommendation)),
		doc=rnd,
	)
	return rnd


def decide(round_name: str, decision: str, notes: str | None = None):
	"""The project manager's decision. Moves the task through the workflow."""
	try:
		return _decide(round_name, decision, notes)
	finally:
		# a delegate acts for someone on this one task only (bulk actions loop over many)
		frappe.flags.anant_acting_for = None


def _decide(round_name: str, decision: str, notes: str | None = None):
	if decision not in ("Approved", "Sent back"):
		frappe.throw(_("Select Approve or Return for Amendment."))
	rnd = _lock_round(round_name)
	if rnd.status not in OPEN:
		frappe.throw(_("This review round is already closed."))
	task = frappe.get_doc("Task", rnd.task)
	require_access(task)
	from anant.services import levels

	wf_map = workflows.get_map(task.get("company"))
	row = levels.level_row(task, wf_map)
	if row is not None and levels.is_multi(wf_map) and not levels.is_final(row, wf_map):
		frappe.throw(
			_("This task is at {0}. The final decision follows that level.").format(levels.label_of(row)),
			title=_("Final Review Level Not Reached"),
		)
	me = frappe.session.user
	# with a workflow, the roles on its steps out of this state decide who may approve (a Director
	# or Client Approver needs no Anant permission); otherwise the decide permission does
	roles = levels.roles_at(wf_map.workflow, row.workflow_state, wf_map) if (wf_map and row is not None) else []
	own_role = me == "Administrator" or bool(own_roles(me) & set(roles))
	from anant.services.access import acting_for_workflow_roles

	role_boss = None if own_role or not roles else acting_for_workflow_roles(roles, task.get("company"), me)
	if roles and (own_role or role_boss):
		from anant.services.team import is_member

		if role_boss and is_member(task, role_boss):
			frappe.throw(
				_("You are the delegate for {0}, who is assigned to this task. You cannot act on it.").format(full_name(role_boss)),
				frappe.PermissionError,
			)
		boss = role_boss
		frappe.flags.anant_acting_for = boss
	else:
		require_any_access(CAN_DECIDE)
		boss = check_delegation(task, CAN_DECIDE)
	not_on_own_task(task, "decide on")
	if boss and rnd.reviewer == boss:
		frappe.throw(
			_("{0} submitted the recommendation for this review round. You cannot decide on their behalf.").format(full_name(boss)),
			frappe.PermissionError,
		)
	if rnd.reviewer and rnd.reviewer == me and me != "Administrator":
		frappe.throw(
			_("You submitted the recommendation for this review round. A different user must make the decision."),
			frappe.PermissionError,
		)
	if decision == "Sent back" and not (notes or "").strip():
		frappe.throw(_("Reason for amendment is required."))
	_set_decision(rnd, decision, notes)
	frappe.flags.anant_decision_in_progress = True
	try:
		if decision == "Sent back":
			write_amendment_remarks(task, notes)
		if decision == "Approved":
			moved = _move_forward(task)
		else:
			from anant.services.access import acting_roles

			with acting_roles(frappe.flags.get("anant_acting_for")):
				moved = workflows.apply_to_stage(task, STAGE_CHANGES, required=False)
	finally:
		frappe.flags.anant_decision_in_progress = False
		frappe.flags.anant_amendment_notes = None
	if not moved and workflows.active_workflow():
		frappe.msgprint(
			_("Decision recorded. No workflow transition is available to you from this state. Move the task manually."),
			alert=True,
		)
	activity.notify(
		team_users(task),
		_("{0}: {1}").format(task.subject, _("approved") if decision == "Approved" else _("amendment required")),
		doc=rnd,
		message=notes,
	)
	return rnd


def _lock_round(round_name: str):
	if not frappe.db.get_value("Anant Review Round", round_name, "name", for_update=True):
		frappe.throw(_("Review round {0} was not found.").format(round_name), frappe.DoesNotExistError)
	return frappe.get_doc("Anant Review Round", round_name)


def _set_decision(rnd, decision, notes):
	rnd.decision = decision
	rnd.decision_notes = notes
	rnd.decided_by = frappe.session.user
	rnd.decided_on = now_datetime()
	rnd.status = decision
	rnd.save(ignore_permissions=True)
	activity.log(
		rnd.task,
		"Review",
		_("Round {0}: {1} by {2}").format(rnd.round_no, _(decision), full_name(frappe.session.user)),
		reference=rnd,
	)


def _move_forward(task) -> bool:
	"""Approve: prefer a Done state, else the next state that is not a step back."""
	if not workflows.task_state(task):
		return workflows.apply_to_stage(task, STAGE_DONE, required=False)
	from anant.services.access import acting_roles

	with acting_roles(frappe.flags.get("anant_acting_for")):
		options = workflows.transitions_for(task)
	for preferred in (STAGE_DONE,):
		for t in options:
			if t["stage"] == preferred:
				return _apply(task, t["action"])
	for t in options:
		if t["stage"] not in (STAGE_CHANGES, STAGE_CANCELLED) and not t["open_review"]:
			return _apply(task, t["action"])
	return False


def _apply(task, action):
	"""Take a workflow step. A delegate takes it with the roles of the person they act for, so
	the workflow lets them take that person's steps."""
	from anant.services.access import acting_roles

	with acting_roles(frappe.flags.get("anant_acting_for")):
		workflows.run_step(task.name, action)
	return True


def _review_roles(user: str) -> tuple[set, set]:
	"""Roles that act at a review level of any live map, and those the user holds (own or through
	a delegation), for deciding fast whether the Review Queue has anything for them."""
	from anant.services import levels

	workflow = workflows.active_workflow()
	if not workflow or not workflows.state_field():
		return set(), set()
	roles = set()
	wf_map = workflows.get_map(None, workflow)
	for row in levels.level_rows(wf_map) if wf_map else []:
		roles |= set(levels.roles_at(workflow, row.workflow_state, wf_map))

	from anant.services.access import delegations_to

	held = own_roles(user)
	for d in delegations_to(user):
		held |= own_roles(d.from_user)
	return roles, held & roles


def queue(user: str | None = None) -> list[dict]:
	"""Open rounds for the Review Queue: the ones the user can act on now (needs_my_action), and
	for people who decide, the ones waiting on someone else. Not their own tasks, and only
	projects they may see."""
	from anant.services import levels
	from anant.services.access import acting_for_workflow_roles, acting_roles

	user = user or frappe.session.user
	can_review = user == "Administrator" or has_access(CAN_REVIEW, user)
	can_decide = user == "Administrator" or has_access(CAN_DECIDE, user)
	_level_roles, my_level_roles = _review_roles(user)
	if not (can_review or can_decide or my_level_roles):
		return []
	from anant.services.access import visible_projects

	# filter in the query, then limit: the person's own tasks and projects they cannot see are left
	# out first, so a busy site cannot push their rounds past the limit (audit F-17)
	filters = {"status": ["in", OPEN]}
	or_filters = None
	if user != "Administrator":
		mine = frappe.get_all("Anant Task Member", filters={"parenttype": "Task", "user": user}, pluck="parent")
		if mine:
			filters["task"] = ["not in", mine]
		projects = visible_projects(user)
		if projects is not None:
			or_filters = [["project", "in", projects], ["project", "is", "not set"]]
	rounds = frappe.get_all(
		"Anant Review Round",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"task",
			"task_subject",
			"project",
			"company",
			"round_no",
			"status",
			"submitted_by",
			"submitted_on",
			"submission_notes",
			"reviewer",
			"recommendation",
			"reviewer_notes",
		],
		order_by="submitted_on desc",
		limit=500,
	)
	own_review = user == "Administrator" or has_access(CAN_REVIEW, user, own_only=True)
	own_decide = user == "Administrator" or has_access(CAN_DECIDE, user, own_only=True)
	my_roles = own_roles(user)
	rounds = [r for r in rounds if user_can_access_project(user, r.project, r.company)]
	# one query each for the teams, the earlier rounds and the round steps of every task listed
	tasks = list({r.task for r in rounds}) or [""]
	teams = {}
	for m in frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task", "parent": ["in", tasks]}, fields=["parent", "user"]
	):
		teams.setdefault(m.parent, set()).add(m.user)
	former = {
		t.name: set((t.anant_former_members or "").splitlines()) - {""}
		for t in frappe.get_all("Task", filters={"name": ["in", tasks]}, fields=["name", "anant_former_members"])
	}
	earlier_by_task = {}
	for e in frappe.get_all(
		"Anant Review Round",
		filters={"task": ["in", tasks]},
		fields=["task", "round_no", "decision", "decision_notes", "reviewer_notes", "decided_on"],
		order_by="round_no desc",
	):
		earlier_by_task.setdefault(e.task, []).append(e)
	steps_by_round = {}
	for st in frappe.get_all(
		"Anant Review Step",
		filters={"parenttype": "Anant Review Round", "parent": ["in", [r.name for r in rounds] or [""]]},
		fields=["parent", "level", "level_label", "workflow_state", "role", "action", "outcome", "by_user", "acting_for", "on", "notes"],
		order_by="idx asc",
	):
		steps_by_round.setdefault(st.parent, []).append(st)
	files = {}
	for f in frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Task", "attached_to_name": ["in", tasks], "is_folder": 0},
		fields=["attached_to_name", "file_name", "file_url", "creation"],
		order_by="creation desc",
	):
		files.setdefault(f.pop("attached_to_name"), []).append(f)
	maps = {}
	has_workflow = bool(workflows.state_field())
	out = []
	for r in rounds:
		team = teams.get(r.task, set())
		if user in team:
			continue
		if user != "Administrator" and user in former.get(r.task, ()):
			continue
		team = team | former.get(r.task, set())  # nobody acts for someone who was on the task
		if r.company not in maps:
			maps[r.company] = workflows.get_map(r.company)
		wf_map = maps[r.company]
		task_doc = frappe.get_doc("Task", r.task)
		row = levels.level_row(task_doc, wf_map) if wf_map else None
		roles = levels.roles_at(wf_map.workflow, row.workflow_state, wf_map) if (wf_map and row) else []
		holds_role = user == "Administrator" or bool(my_roles & set(roles))
		# who the user covers for on this round (Out of office), if anyone
		boss = None
		if roles and not holds_role:
			boss = acting_for_workflow_roles(roles, r.company, user)
		if not boss and not own_decide and (not levels.is_multi(wf_map) or levels.is_final(row, wf_map)):
			boss = acting_for(CAN_DECIDE, r.company, user)
		if not boss and not (own_review or own_decide or holds_role):
			boss = acting_for(CAN_REVIEW, r.company, user)
		if boss and boss in team:
			boss = None
		steps = steps_by_round.get(r.name, [])
		if has_workflow and wf_map:
			with acting_roles(boss):  # a delegate sees the steps of the person they act for
				actions = levels.actions_for(task_doc, wf_map, boss) if row is not None else []
			actors = {user} | ({boss} if boss else set())
			acted_earlier = user != "Administrator" and any(
				st.outcome != "Skipped"
				and row is not None
				and cint(st.level) != cint(row.review_level)
				and (st.by_user in actors or (st.get("acting_for") and st.acting_for in actors))
				for st in steps
			)
			needs = bool(actions) and not acted_earlier
		else:
			actions = []
			may_decide = own_decide or bool(boss and acting_for(CAN_DECIDE, r.company, user) == boss)
			may_recommend = own_review or bool(boss)
			needs = may_decide or (may_recommend and r.status == "Waiting for review")
		if not needs and not (can_decide and (own_decide or boss)):
			continue
		r.needs_my_action = 1 if needs else 0
		r.acting_for = boss
		r.acting_for_name = full_name(boss)
		r.submitted_by_name = full_name(r.submitted_by)
		r.reviewer_name = full_name(r.reviewer)
		r.display_state = workflows.task_display_state(task_doc)
		rnd = frappe._dict(name=r.name, task=r.task, steps=steps)
		r.update(levels.round_view(rnd, task_doc, wf_map, actions))
		r.earlier = [
			{k: e[k] for k in ("round_no", "decision", "decision_notes", "reviewer_notes", "decided_on")}
			for e in earlier_by_task.get(r.task, [])
			if e.round_no < r.round_no
		]
		r.attachments = files.get(r.task, [])
		out.append(r)
	from anant.services import sla

	sla.annotate(out, "Anant Review Round", "submitted_on")
	return out


