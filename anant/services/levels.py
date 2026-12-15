"""Review levels: a review chain taken from the company's own Task workflow.

Every workflow state mapped with "Open a review round" is a review level. Levels are ordered
along the workflow (level 1 is reached first) and carry the company's own names, for example
"Tech Lead review" then "Team Lead approval". The level marked "Final decision" ends the round.

Who may act at a level is what the workflow allows there (its roles and conditions), so a
company builds the chain in the Workflow builder and Anant follows it. Each action at a level is kept as a
step on the review round, whether it was taken in Anant or with the standard workflow buttons.

A workflow with one review state works exactly as before: the reviewer recommends and the
project manager decides.
"""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from anant.constants import (
	CAN_DECIDE,
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_IN_REVIEW,
)
from anant.services import activity, workflows
from anant.services.access import clears_acting_for, require_access, user_can_access_project
from anant.services.common import full_name, not_on_own_task

OUTCOMES = ("Recommended approval", "Recommended changes", "Passed on", "Approved", "Sent back", "Skipped")


# ---------------------------------------------------------------- the levels of a map


def level_rows(wf_map) -> list:
	"""The review levels of a map, in order."""
	if not wf_map:
		return []
	rows = [r for r in wf_map.states if r.open_review and cint(r.review_level)]
	return sorted(rows, key=lambda r: cint(r.review_level))


def is_multi(wf_map) -> bool:
	return len(level_rows(wf_map)) > 1


def final_row(wf_map):
	rows = level_rows(wf_map)
	if not rows:
		return None
	marked = [r for r in rows if r.final_level]
	return marked[-1] if marked else rows[-1]


def is_final(row, wf_map) -> bool:
	final = final_row(wf_map)
	return bool(final and row and final.workflow_state == row.workflow_state)


def level_row(task, wf_map=None):
	"""The level the task is at now, or None when it is not at a review level."""
	wf_map = wf_map if wf_map is not None else workflows.get_map(task.get("company"))
	row = workflows.state_row(task, wf_map) if wf_map else None
	return row if row and row.open_review and cint(row.review_level) else None


def label_of(row) -> str:
	if not row:
		return ""
	return row.level_label or row.workflow_state


def roles_at(workflow: str, state: str, wf_map=None) -> list[str]:
	"""Roles the workflow lets act on a task in `state` (not counting cancel steps). Cancel steps
	are read from the saved map when there is one, so custom-named cancel states count."""
	wf = frappe.get_cached_doc("Workflow", workflow)
	if wf_map is not None and wf_map.get("states"):
		cancelled = {r.workflow_state for r in wf_map.states if workflows.is_cancelled_state(r) or r.stage == STAGE_CANCELLED}
	else:
		cancelled = {r["workflow_state"] for r in workflows.suggested_rows(workflow) if r.get("is_cancelled")}
	return sorted({t.allowed for t in wf.transitions if t.state == state and t.next_state not in cancelled})


def acted_role(task, state: str, action: str, user: str | None = None, boss: str | None = None) -> str | None:
	"""The workflow role someone used to take `action` from `state`: the first role on a matching
	step that they (or the person they cover for) hold."""
	import frappe.permissions as perms

	workflow = workflows.active_workflow()
	if not workflow or not state:
		return None
	user = user or frappe.session.user
	allowed = []
	for t in frappe.get_cached_doc("Workflow", workflow).transitions:
		if t.state == state and (not action or t.action == action) and t.allowed not in allowed:
			allowed.append(t.allowed)
	if not allowed:
		return None
	if user == "Administrator" or len(allowed) == 1:
		return allowed[0]
	held = set(perms.get_roles(user)) | (set(perms.get_roles(boss)) if boss else set())
	return next((r for r in allowed if r in held), allowed[0])


def detect(workflow: str, rows: list[dict], force: bool = False) -> list[dict]:
	"""Number the review states of a map along the workflow and pick the final level.

	Order: the states reached first from the workflow's first state come first. The final level
	is the last review state with a step out of review that is not a send back or a cancel.
	Values someone already set are kept unless `force`.
	"""
	wf = frappe.get_doc("Workflow", workflow)
	stage = {r["workflow_state"]: r.get("stage") for r in rows}
	flags = {r["workflow_state"]: r for r in rows}
	review = [r for r in rows if cint(r.get("open_review"))]
	if not review:
		return rows
	if not force and all(cint(r.get("review_level")) for r in review):
		return rows
	start = wf.states[0].state if wf.states else None
	depth = {start: 0} if start else {}
	queue = [start] if start else []
	while queue:
		state = queue.pop(0)
		for t in wf.transitions:
			if t.state == state and t.next_state not in depth:
				depth[t.next_state] = depth[state] + 1
				queue.append(t.next_state)
	order = {s.state: i for i, s in enumerate(wf.states)}
	review.sort(key=lambda r: (depth.get(r["workflow_state"], 999), order.get(r["workflow_state"], 999)))
	review_states = {r["workflow_state"] for r in review}
	finals = []
	for n, r in enumerate(review, start=1):
		r["review_level"] = n
		if force:
			r["level_label"] = ""  # blank: the state's own name is shown
		leaves = any(
			t.state == r["workflow_state"]
			and t.next_state not in review_states
			and t.next_state in stage
			and stage.get(t.next_state) not in (STAGE_CHANGES, STAGE_CANCELLED)
			and not cint(flags.get(t.next_state, {}).get("is_rework"))
			and not cint(flags.get(t.next_state, {}).get("is_cancelled"))
			for t in wf.transitions
		)
		if leaves:
			finals.append(r)
	final = finals[-1] if finals else review[-1]
	for r in review:
		r["final_level"] = 1 if r is final else 0
	return rows


def describe(wf_map) -> list[dict]:
	"""The levels with their names and the roles that act at each, for setup screens."""
	return [
		{
			"level": cint(r.review_level),
			"label": label_of(r),
			"workflow_state": r.workflow_state,
			"final": is_final(r, wf_map),
			"roles": roles_at(wf_map.workflow, r.workflow_state, wf_map),
		}
		for r in level_rows(wf_map)
	]


# ---------------------------------------------------------------- people at a level


def people_at(task, row, exclude=()) -> list[str]:
	"""Enabled users the workflow lets act at this level who may see the task, minus `exclude`."""
	wf_map = workflows.get_map(task.get("company"))
	if not wf_map or not row:
		return []
	roles = roles_at(wf_map.workflow, row.workflow_state, wf_map)
	if not roles:
		return []
	users = frappe.get_all(
		"Has Role",
		filters={"role": ["in", roles], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)
	exclude = set(exclude or ()) | {"Administrator", "Guest"}
	enabled = set(
		frappe.get_all("User", filters={"name": ["in", users or [""]], "enabled": 1, "user_type": "System User"}, pluck="name")
	)
	return sorted(u for u in enabled if u not in exclude and user_can_access_project(u, task.get("project"), task.get("company")))


# ---------------------------------------------------------------- steps on a round


def _round_for(task_name: str, open_only: bool = True):
	from anant.services.reviews import OPEN

	filters = {"task": task_name}
	if open_only:
		filters["status"] = ["in", OPEN]
	name = frappe.db.get_value("Anant Review Round", filters, "name", order_by="round_no desc")
	return frappe.get_doc("Anant Review Round", name) if name else None


def infer_action(task, old_state: str, new_state: str) -> str:
	"""The workflow action that moved the task, when it was moved with the standard workflow buttons."""
	if frappe.flags.get("anant_level_action"):
		return frappe.flags.anant_level_action
	workflow = workflows.active_workflow()
	if not workflow:
		return ""
	wf = frappe.get_cached_doc("Workflow", workflow)
	actions = []
	for t in wf.transitions:
		if t.state == old_state and t.next_state == new_state and t.action not in actions:
			actions.append(t.action)
	if len(actions) <= 1:
		return actions[0] if actions else ""
	# Two actions lead to the same state (for example Recommend Approval and Recommend Amendment):
	# a reason written on this save means the one that asks for a reason.
	before = task.get_doc_before_save() if hasattr(task, "get_doc_before_save") else None
	from anant.services.reviews import _remarks_field

	field = _remarks_field()
	wrote_reason = bool(task.get(field)) and (not before or before.get(field) != task.get(field))
	asking = [a for a in actions if workflows.needs_reason(a, None)]
	plain = [a for a in actions if a not in asking]
	if wrote_reason and asking:
		return asking[0]
	return (plain or actions)[0]


def outcome_for(action: str, new_row, new_stage: str) -> str:
	if new_stage == STAGE_CHANGES:
		return "Sent back"
	if new_row is not None and new_row.open_review:
		return "Recommended changes" if workflows.needs_reason(action, None) else "Recommended approval"
	if new_stage == STAGE_IN_REVIEW:
		return "Passed on"
	return "Approved"


def add_step(
	rnd, row, action: str, outcome: str, notes: str | None = None, user: str | None = None, role: str | None = None
):
	user = user or frappe.session.user
	if not role and row is not None and action:
		role = acted_role(None, row.workflow_state, action, user, frappe.flags.get("anant_acting_for"))
	rnd.append(
		"steps",
		{
			"level": cint(row.review_level) if row else 0,
			"level_label": label_of(row),
			"workflow_state": row.workflow_state if row else None,
			"role": role,
			"action": action,
			"outcome": outcome,
			"by_user": user,
			"acting_for": frappe.flags.get("anant_acting_for"),
			"on": now_datetime(),
			"notes": notes,
		},
	)


def _set_via(task, levels: list[int]):
	via = ",".join(str(n) for n in sorted(set(levels))) or None
	frappe.db.set_value("Task", task.name, "anant_review_via", via, update_modified=False)
	task.anant_review_via = via


def _via(task) -> list[int]:
	return [cint(x) for x in (task.get("anant_review_via") or "").split(",") if cint(x)]


def check_one_level(rnd, row, user: str):
	"""Nobody acts at two levels of one review round: the person who recommended at the first
	level cannot also approve at the next."""
	if user == "Administrator" or rnd is None or row is None:
		return
	earlier = [s for s in rnd.steps if s.by_user == user and s.outcome != "Skipped" and s.level != cint(row.review_level)]
	if earlier:
		frappe.throw(
			_("You already acted on this round at {0}, so someone else has to act at {1}.").format(
				earlier[-1].level_label, label_of(row)
			),
			frappe.PermissionError,
		)


def on_state_change(task, before, old_row, row, wf_map):
	"""Keep the review round in step with a move between workflow states (called from the Task
	dispatcher after the round was opened or closed)."""
	from anant.services.settings import feature_on

	if not feature_on("enable_reviews") or not wf_map:
		return
	old_level = old_row if old_row is not None and old_row.open_review and cint(old_row.review_level) else None
	new_level = row if row is not None and row.open_review and cint(row.review_level) else None
	if not old_level and not new_level:
		return
	old_state = old_row.workflow_state if old_row is not None else workflows.task_state(before)
	new_state = workflows.task_state(task)
	action = infer_action(task, old_state, new_state) if old_level else ""
	notes = frappe.flags.get("anant_level_notes")

	if old_level and new_level:
		# moved from one level to the next (or back to an earlier one) inside the round
		rnd = _round_for(task.name)
		if not rnd:
			return
		outcome = outcome_for(action, new_level, task.anant_stage)
		if outcome == "Recommended changes" and not notes:
			from anant.services.reviews import amendment_remarks

			notes = amendment_remarks(task) or None
		add_step(rnd, old_level, action, outcome, notes)
		rnd.reviewer = frappe.session.user
		rnd.recommendation = "Changes needed" if outcome == "Recommended changes" else "Approve"
		rnd.reviewer_notes = notes
		rnd.recommended_on = now_datetime()
		rnd.status = "Recommended" if is_final(new_level, wf_map) else "Waiting for review"
		_move_round_to(rnd, new_level)
		rnd.save(ignore_permissions=True)
		_set_via(task, _via(task) + [cint(old_level.review_level)])
		activity.log(
			task,
			"Review",
			_("{0}: {1} by {2}").format(label_of(old_level), _(outcome), full_name(frappe.session.user)),
			reference=rnd,
		)
		if outcome == "Recommended changes":
			_tell_team(task, rnd, old_level, outcome, notes)
		_arrived(task, rnd, new_level, wf_map)
	elif new_level:
		# the round just opened at its first level
		rnd = _round_for(task.name)
		if not rnd:
			return
		_move_round_to(rnd, new_level)
		rnd.save(ignore_permissions=True)
		_set_via(task, [])
		_arrived(task, rnd, new_level, wf_map)
	else:
		# left the round: approved or sent back (the round was closed just before)
		rnd = _round_for(task.name, open_only=False)
		if rnd and task.anant_stage != STAGE_CANCELLED:
			outcome = "Sent back" if task.anant_stage == STAGE_CHANGES else "Approved"
			add_step(rnd, old_level, action, outcome, notes or rnd.decision_notes)
			if outcome == "Sent back" and (
				frappe.flags.get("anant_level_action") or not frappe.flags.get("anant_decision_in_progress")
			):
				# reviews.decide tells the team itself; a step taken at a level does not
				_tell_team(task, rnd, old_level, outcome, notes or rnd.decision_notes)
		if rnd:
			rnd.current_level = 0
			rnd.current_level_label = None
			rnd.save(ignore_permissions=True)
		_set_via(task, [])


def _tell_team(task, rnd, row, outcome: str, notes: str | None):
	"""Tell the task's people that a reviewer asked for changes, with what to change."""
	from anant.services.team import team_users

	activity.notify(
		team_users(task),
		_("{0}: {1} asked for changes").format(task.subject, label_of(row)),
		doc=task,
		message=notes,
	)


def feedback(task, rnd=None) -> dict | None:
	"""The latest request for changes on the task's open round, or on the round that just sent it
	back: who asked, at which level, and what to change. For the task's own people."""
	rnd = rnd or _round_for(task.name, open_only=False)
	if not rnd:
		return None
	for st in reversed(rnd.get("steps") or []):
		if st.outcome in ("Recommended changes", "Sent back"):
			return {
				"round": rnd.name,
				"round_no": rnd.round_no,
				"level_label": st.level_label,
				"outcome": st.outcome,
				"by": st.by_user,
				"by_name": full_name(st.by_user),
				"on": st.on,
				"notes": st.notes,
				"open": rnd.status in ("Waiting for review", "Recommended"),
			}
		if st.outcome in ("Approved", "Recommended approval"):
			return None
	return None


def _move_round_to(rnd, row):
	rnd.current_level = cint(row.review_level)
	rnd.current_level_label = label_of(row)


def _arrived(task, rnd, row, wf_map):
	"""The round reached a level: skip it when the project asks for the final approver only,
	otherwise tell the people who act at it."""
	from anant.services.team import share_read

	final = final_row(wf_map)
	if (
		not is_final(row, wf_map)
		and final is not None
		and is_multi(wf_map)
		and task.get("project")
		and frappe.db.get_value("Project", task.project, "anant_skip_early_review")
	):
		field = workflows.state_field()
		values = {field: final.workflow_state}
		values.update(workflows.state_update_values(final.workflow_state))  # the state's own field update
		frappe.db.set_value("Task", task.name, values, update_modified=False)
		task.update(values)
		add_step(rnd, row, "", "Skipped", _("Project {0} goes straight to the final approver.").format(task.project))
		rnd.status = "Waiting for review"
		_move_round_to(rnd, final)
		rnd.save(ignore_permissions=True)
		# a skipped level is not marked as reviewed: conditions that read anant_review_via (who
		# reviewed this round) must not route the work back to a reviewer who never saw it
		if final.get("checks_must_pass"):
			from anant.services import checks

			checks.on_enter_checks_state(task)
		row = final
	from anant.services.team import involved_users

	team = involved_users(task)
	people = people_at(task, row, team)
	for user in people + [d for d in _delegates_of(people, task) if d not in team]:
		share_read(task.name, user, "Review", rnd)  # "Open task" works from the Review Queue (and for anyone covering)
	if is_multi(wf_map):
		activity.notify(people, _("{0} is waiting for {1}").format(task.subject, label_of(row)), doc=task)


# ---------------------------------------------------------------- acting at a level from Anant


def actions_for(task, wf_map=None, boss: str | None = None) -> list[dict]:
	"""Workflow steps the signed-in user can take at the task's current level (cancel left out).

	With `boss` (someone the user covers for, already checked by the caller) the standard read check
	is made for the boss: the delegate may not have been shared the task yet."""
	from anant.services.access import user_can_access_project

	lift = bool(boss) and not task.flags.ignore_permissions and user_can_access_project(boss, task.get("project"), task.get("company"))
	if lift:
		task.flags.ignore_permissions = True
	try:
		return [t for t in workflows.transitions_for(task) if t["stage"] != STAGE_CANCELLED]
	finally:
		if lift:
			task.flags.ignore_permissions = False


def _delegates_of(people, task=None) -> list[str]:
	"""People covering today (Out of office) for any of `people`, for the task's company and
	project when a task is given (a delegation for one company never opens another's tasks)."""
	if not people or not frappe.db.table_exists("Anant Delegation"):
		return []
	day = frappe.utils.today()
	rows = frappe.get_all(
		"Anant Delegation",
		filters={"from_user": ["in", list(people)], "active": 1, "from_date": ["<=", day], "to_date": [">=", day]},
		fields=["to_user", "company"],
	)
	out = []
	for r in rows:
		if task is not None:
			if r.company and task.get("company") and r.company != task.get("company"):
				continue
			if not user_can_access_project(r.to_user, task.get("project"), task.get("company")):
				continue
		if r.to_user not in out:
			out.append(r.to_user)
	return out


def share_with_delegate(from_user: str, to_user: str, company: str | None = None):
	"""When someone starts covering for `from_user`, let them open the tasks now waiting at a
	review level where `from_user` acts."""
	from anant.services.reviews import OPEN
	from anant.services.team import share_read

	filters = {"status": ["in", OPEN]}
	if company:
		filters["company"] = company
	# every open round of the company (no cut before the filter, audit F-17), excluding tasks the
	# person away or the person covering is on, before any task is loaded
	rounds = set(frappe.get_all("Anant Review Round", filters=filters, pluck="task", limit=0))
	theirs = set(
		frappe.get_all(
			"Anant Task Member",
			filters={"parenttype": "Task", "user": ["in", [from_user, to_user]], "parent": ["in", list(rounds) or [""]]},
			pluck="parent",
		)
	)
	for name in rounds - theirs:
		task = frappe.get_doc("Task", name)
		row = level_row(task, workflows.get_map(task.get("company")))
		if row is None:
			continue
		from anant.services.team import involved_users

		team = involved_users(task)
		if to_user in team or from_user in team:
			continue
		if not user_can_access_project(to_user, task.get("project"), task.get("company")):
			continue  # the person covering cannot see this project, so it is not shared with them
		if from_user in people_at(task, row, team):
			share_read(task.name, to_user, "Review", _round_for(task.name))


@clears_acting_for
def act(round_name: str, action: str, notes: str | None = None):
	"""Take a workflow step at the task's current review level, with the reason when it sends
	work back. The step is kept on the round."""
	from anant.services import reviews

	rnd = reviews._lock_round(round_name)
	if rnd.status not in reviews.OPEN:
		frappe.throw(_("This review round is already closed."))
	task = frappe.get_doc("Task", rnd.task)
	require_access(task)
	not_on_own_task(task, "review")
	from anant.constants import CAN_REVIEW
	from anant.services.access import acting_for, acting_for_workflow_roles, acting_roles
	from anant.services.team import is_involved

	wf_map = workflows.get_map(task.company)
	row = level_row(task, wf_map)
	if row is None:
		frappe.throw(_("This task is not at a review level of the workflow."))
	roles = roles_at(wf_map.workflow, row.workflow_state, wf_map)
	me = frappe.session.user
	# who the person covers for (Out of office): someone holding the workflow's own role at this
	# level, or for older setups the review or decide permission
	frappe.flags.anant_acting_for = None
	boss = acting_for_workflow_roles(roles, task.company, me)
	if not boss and me != "Administrator" and not (set(frappe.get_roles(me)) & set(roles)):
		boss = acting_for(CAN_DECIDE if is_final(row, wf_map) else CAN_REVIEW, task.company, me)
	if boss and is_involved(task, boss):
		frappe.throw(
			_("You are acting for {0}, who is or was one of this task's users, so you cannot act on it.").format(full_name(boss)),
			frappe.PermissionError,
		)
	frappe.flags.anant_acting_for = boss
	try:
		check_one_level(rnd, row, me)
	except frappe.PermissionError:
		frappe.flags.anant_acting_for = None
		raise
	with acting_roles(boss):
		step = next((t for t in actions_for(task, wf_map, boss) if t["action"] == action), None)
	if not step:
		frappe.flags.anant_acting_for = None
		if roles and action in {t.action for t in frappe.get_cached_doc("Workflow", wf_map.workflow).transitions if t.state == row.workflow_state}:
			frappe.throw(_("Only {0} can take this step on this task.").format(", ".join(roles)), frappe.PermissionError)
		frappe.throw(_("'{0}' is not a step you can take on this task now.").format(_(action)))
	notes = (notes or "").strip()
	if step.get("needs_reason") and not notes:
		frappe.throw(workflows.reason_needed_message(action))
	frappe.flags.anant_level_action = action
	frappe.flags.anant_level_notes = notes or None
	if boss:
		from anant.services.team import share_read

		share_read(task.name, me, "Review", rnd)  # the person covering can open the task they act on
	try:
		if step["stage"] == STAGE_CHANGES:
			reviews.write_amendment_remarks(task, notes)
			reviews._set_decision(rnd, "Sent back", notes)
			frappe.flags.anant_decision_in_progress = True
		elif not step["open_review"]:
			# leaving the review levels (to done, or to a state where checks run) is the decision.
			# The workflow offered this step to the person (or the one they cover for), so its own
			# role decides: a Director or Client Approver needs no Anant permission for it.
			if not is_final(row, wf_map) and step.get("next_state") not in {
				t.next_state for t in frappe.get_cached_doc("Workflow", wf_map.workflow).transitions if t.state == row.workflow_state
			}:
				frappe.throw(_("The workflow does not allow this step from {0}.").format(label_of(row)), frappe.PermissionError)
			reviews._set_decision(rnd, "Approved", notes)
			frappe.flags.anant_decision_in_progress = True
		reviews._apply(task, action)
	finally:
		frappe.flags.anant_level_action = None
		frappe.flags.anant_level_notes = None
		frappe.flags.anant_decision_in_progress = False
		frappe.flags.anant_amendment_notes = None
		frappe.flags.anant_acting_for = None
	return frappe.get_doc("Anant Review Round", rnd.name)


def round_view(rnd, task=None, wf_map=None, actions=None) -> dict:
	"""Level details of a round for the Review Queue and the task screens."""
	task = task or frappe.get_cached_doc("Task", rnd.task)
	wf_map = wf_map if wf_map is not None else workflows.get_map(task.get("company"))
	rows = level_rows(wf_map)
	row = level_row(task, wf_map)
	workflow = wf_map.workflow if wf_map else None
	return {
		"round": rnd.name,
		"multi_level": len(rows) > 1,
		"levels": [
			{
				"level": cint(r.review_level),
				"label": label_of(r),
				"workflow_state": r.workflow_state,
				"final": is_final(r, wf_map),
				"roles": roles_at(workflow, r.workflow_state, wf_map),
			}
			for r in rows
		],
		"current_level": cint(row.review_level) if row else 0,
		"current_label": label_of(row),
		"current_state": row.workflow_state if row else workflows.task_state(task),
		"current_roles": roles_at(workflow, row.workflow_state, wf_map) if (workflow and row) else [],
		"at_final": bool(row and is_final(row, wf_map)),
		"steps": [
			{
				"level": s.level,
				"level_label": s.level_label,
				"workflow_state": s.get("workflow_state") or "",
				"role": s.get("role") or "",
				"action": s.action,
				"outcome": s.outcome,
				"by": s.by_user,
				"by_name": full_name(s.by_user),
				"acting_for_name": full_name(s.acting_for) if s.acting_for else "",
				"on": s.on,
				"notes": s.notes,
			}
			for s in (rnd.get("steps") or [])
		],
		"actions": actions if actions is not None else [],
	}


NEVER_AUTO_ACCESS = ("Administrator", "System Manager", "All", "Guest", "Desk User")


def approves_at_a_level(user: str) -> bool:
	"""True when one of the user's roles takes a step at a review level of a live workflow map (for
	example a Director who approves through the workflow role, with no Anant permission)."""
	mine = set(frappe.get_roles(user))
	for name in frappe.get_all("Anant Workflow Map", filters={"status": "Active"}, pluck="name"):
		wf_map = frappe.get_cached_doc("Anant Workflow Map", name)
		for row in level_rows(wf_map):
			if mine & set(roles_at(wf_map.workflow, row.workflow_state, wf_map)):
				return True
	return False


def review_access_proposals(wf_map) -> list[dict]:
	"""The permissions the roles of a review chain need to act, as rows {"access", "role", "label"}.
	Nothing is given: the administrator agrees to them in Anant Setup (see give_access).

	Every review-level role needs "Review submitted work" (Review Queue and the project access it
	needs). The workflow's own role is what lets them approve at the final level, so a Director or
	Client Approver needs nothing more. Only when the map asks for it ("Give final-level roles Team
	Board & Approvals access") do final-level roles get "Decide on reviews and approve requests",
	and never roles that do the work (have "Work on tasks"). Roles that already review or decide are
	left out."""
	from anant.constants import CAN_REVIEW, CAN_WORK
	from anant.services.access import access_roles, label

	if not wf_map:
		return []
	# a single review level counts too: its roles make the final decision
	held = access_roles()
	deciders = set(held.get(CAN_DECIDE, set()))
	have = set(held.get(CAN_REVIEW, set())) | deciders
	workers = set(held.get(CAN_WORK, set()))
	out = []
	for row in level_rows(wf_map):
		final = is_final(row, wf_map)
		for role in roles_at(wf_map.workflow, row.workflow_state, wf_map):
			if role in NEVER_AUTO_ACCESS or role in deciders:
				continue
			if final and cint(wf_map.get("grant_decide_duty_on_final")) and role not in workers:
				key = CAN_DECIDE
			elif role in have:
				continue
			else:
				key = CAN_REVIEW
			row_out = {"access": key, "role": role, "label": label(key)}
			if row_out not in out:
				out.append(row_out)
	return out


def give_access(rows: list[dict]) -> list[str]:
	"""Give the permissions an administrator agreed to (from review_access_proposals), as Custom
	DocPerm rows like Role Permission Manager makes. Rows already held are skipped; roles that may
	never get Anant permissions are refused. Returns "permission: role" per row given."""
	from anant.constants import ACCESS_KEYS
	from anant.install import setup_project_access
	from anant.services.access import check_role_may_have_access, grant, label

	added = []
	for row in rows or []:
		key, role = row.get("access"), row.get("role")
		if key not in ACCESS_KEYS or not role:
			continue
		check_role_may_have_access(role)
		if grant(key, role):
			added.append(f"{label(key)}: {role}")
	if added:
		setup_project_access()
	return added


def ensure_review_access(wf_map) -> list[str]:
	"""Give the roles of a review chain the permissions they need straight away (see
	review_access_proposals). Only for explicit callers such as the v1 import; saving a map or
	running migrate only proposes them."""
	return give_access(review_access_proposals(wf_map))


def waiting_steps(user: str | None = None, limit: int = 100) -> list[dict]:
	"""Tasks outside a review level that wait on a reviewer's workflow step, for example an
	amendment the Tech Lead passes on to the task owner. These are states whose steps only
	review-level roles may take."""

	user = user or frappe.session.user
	workflow = workflows.active_workflow()
	field = workflows.state_field()
	if not workflow or not field:
		return []
	# each company can have its own map of the workflow: gather the waiting states of all of them
	companies = {None} | set(
		frappe.get_all("Anant Workflow Map", filters={"workflow": workflow}, pluck="company", distinct=True)
	)
	wf = frappe.get_cached_doc("Workflow", workflow)
	mine = set(frappe.get_roles(user))
	states = set()
	for company in companies:
		wf_map = workflows.get_map(company)
		if not is_multi(wf_map):
			continue
		level_states = {r.workflow_state for r in level_rows(wf_map)}
		reviewer_roles = set()
		for r in level_rows(wf_map):
			reviewer_roles |= set(roles_at(workflow, r.workflow_state, wf_map))
		stage_of = {r.workflow_state: r.stage for r in wf_map.states}
		for s in wf.states:
			if s.state in level_states or stage_of.get(s.state) in (STAGE_CANCELLED, None):
				continue
			allowed = {t.allowed for t in wf.transitions if t.state == s.state and stage_of.get(t.next_state) != STAGE_CANCELLED}
			if allowed and allowed <= reviewer_roles and (allowed & mine or user == "Administrator"):
				states.add(s.state)
	if not states:
		return []
	states = sorted(states)
	tasks = frappe.get_all(
		"Task",
		filters={field: ["in", states]},
		fields=["name", "subject", "project", "company", "modified", f"{field} as workflow_state"],
		order_by="modified desc",
		limit=0,
	)
	# the cheap filters (projects, the person's own tasks) run on every waiting task before the
	# list is cut, so a busy site cannot push out the ones this person may act on (audit F-17)
	own = set(
		frappe.get_all(
			"Anant Task Member",
			filters={"parenttype": "Task", "user": user, "parent": ["in", [t.name for t in tasks] or [""]]},
			pluck="parent",
		)
	)
	out = []
	for t in tasks:
		if len(out) >= limit:
			break
		if t.name in own or not user_can_access_project(user, t.project, t.company):
			continue
		doc = frappe.get_doc("Task", t.name)
		steps = actions_for(doc)
		if steps:
			t.actions = steps
			out.append(t)
	return out
