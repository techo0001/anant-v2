"""Who may take which workflow step on a task, on top of the roles the workflow names.

workflows give a step to a role. On many sites every employee has the same role, so the
role alone would let anyone cancel or move anyone's task. Anant narrows that down:

- Cancelling a task: a project manager (the "Decide on reviews" permission) or the task's own Task Owner.
- A project manager who is one of the task users may take every step the workflow gives their role.
  One who is not does not do the task's work (start, submit, resubmit, complete): they review,
  approve and cancel, and may move the task on once its work is out of its users' hands (after
  checks, or reopening a done task).
- People on the task (task users) take the working steps: start, submit for review, resubmit,
  and complete once the task is approved (from a state reached only through review, such as
  "Approved"). They do not take review steps on their own task, and
  they cannot jump a task to done while it still needs a review.
- People who are not on the task only take review steps: steps from a review state, and steps
  from a state that only reviewers can act on (for example passing an amendment on to the owner).

The same rules hide the steps on every screen and block the step on save.
"""

import frappe
from frappe import _

from anant.constants import (
	CAN_DECIDE,
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_NOT_STARTED,
)
from anant.services import workflows
from anant.services.access import has_access
from anant.services.settings import feature_on

# Stages in which the task's work is being done: only its own users take steps out of them.
WORKING_STAGES = (STAGE_NOT_STARTED, STAGE_IN_PROGRESS, STAGE_CHANGES)


def reviewer_only_states(workflow: str | None, wf_map) -> set[str]:
	"""States outside review whose steps (cancel left out) only reviewer roles take: none of the
	roles that do the working steps act there, for example passing an amendment on to the owner."""
	if not workflow or not wf_map:
		return set()
	rows = {r.workflow_state: r for r in wf_map.states}
	review_states = {s for s, r in rows.items() if r.open_review}
	if not review_states:
		return set()
	wf = frappe.get_cached_doc("Workflow", workflow)
	stage_of = {s: r.stage for s, r in rows.items()}

	def roles_from(state):
		return {
			t.allowed
			for t in wf.transitions
			if t.state == state and stage_of.get(t.next_state) != STAGE_CANCELLED
		}

	# roles that do the working steps (from not-started and in-progress states)
	worker_roles = set()
	for s, r in rows.items():
		if r.stage in (STAGE_NOT_STARTED, STAGE_IN_PROGRESS) and not r.open_review:
			worker_roles |= roles_from(s)
	out = set()
	for s in rows:
		allowed = roles_from(s)
		if s not in review_states and allowed and not (allowed & worker_roles):
			out.add(s)
	return out


class Rules:
	"""Step rules for one user, built once and applied to many tasks."""

	def __init__(self, user: str | None = None, company: str | None = None):
		self.user = user or frappe.session.user
		self.admin = self.user == "Administrator"
		self.decider = self.admin or has_access(CAN_DECIDE, self.user, own_only=True)
		self._delegated: dict = {}
		self.reviews_on = feature_on("enable_reviews")
		self.workflow = workflows.active_workflow() if workflows.state_field() else None
		self._maps: dict = {}
		self._reviewer_only: dict = {}

	def _for_company(self, company):
		if company not in self._maps:
			wf_map = workflows.get_map(company)
			gated = (
				workflows.gated_states(frappe.get_cached_doc("Workflow", self.workflow), wf_map)
				if self.workflow and wf_map
				else set()
			)
			self._maps[company] = (
				{r.workflow_state: r for r in (wf_map.states if wf_map else [])},
				reviewer_only_states(self.workflow, wf_map),
				gated,
			)
		return self._maps[company]

	def decides_for(self, company) -> bool:
		"""Their own decide permission, or one they have through Out of office for this company."""
		if self.decider:
			return True
		if company not in self._delegated:
			from anant.services.access import acting_for

			self._delegated[company] = bool(acting_for(CAN_DECIDE, company, self.user))
		return self._delegated[company]

	def allows(self, *, company, state, stage, to_stage, member: bool, owner: bool) -> bool:
		"""May this user take a step from `state`/`stage` to `to_stage` on a task?"""
		if self.admin:
			return True
		decider = self.decides_for(company)
		if to_stage == STAGE_CANCELLED:
			return decider or owner
		rows, reviewer_only, gated = self._for_company(company)
		row = rows.get(state) if state else None
		in_review = bool(row and row.open_review) if row is not None else stage == "In review"
		if in_review and member:
			return False  # nobody reviews their own task, a project manager included
		if in_review:
			return True
		if state and state in reviewer_only:
			return not member
		if not member:
			# the task's work (start, submit, resubmit, complete) is for its own users: a project
			# manager who is not one of them acts through reviews, approvals and cancelling, and may
			# still move a task on once its work is out of their hands (after checks, reopening)
			return decider and stage not in WORKING_STAGES
		if decider:
			return True
		if to_stage == STAGE_DONE and stage != STAGE_DONE and self.reviews_on and state not in gated:
			return False  # done only after the review approves it (an "Approved" state counts)
		return True

	def filter(self, task, steps: list[dict], member: bool, owner: bool, company: str | None = None) -> list[dict]:
		state = workflows.task_state(task) or task.get("workflow_state")
		stage = task.get("anant_stage") or STAGE_NOT_STARTED
		return [
			s
			for s in steps
			if self.allows(
				company=company or task.get("company"), state=state, stage=stage, to_stage=s.get("stage"), member=member, owner=owner
			)
		]


def check_move(doc, before, old_stage: str | None, new_stage: str):
	"""Block a step the user may not take. Run in Task.validate for moves made by people."""
	from anant.services.team import is_member, task_owner

	user = frappe.session.user
	rules = Rules(user)
	old_state = workflows.task_state(before)
	member = is_member(before, user)
	if rules.allows(
		company=doc.get("company"),
		state=old_state,
		stage=old_stage or STAGE_NOT_STARTED,
		to_stage=new_stage,
		member=member,
		owner=task_owner(before) == user,
	):
		return
	if not member and new_stage != STAGE_CANCELLED and rules.decides_for(doc.get("company")):
		frappe.throw(
			_(
				"Only assigned users can start, submit and complete this task. Assign yourself to the task or contact the Task Owner."
			),
			frappe.PermissionError,
			title=_("Not Permitted"),
		)
	if new_stage == STAGE_CANCELLED:
		frappe.throw(
			_("Only a project manager or the Task Owner can cancel this task."),
			frappe.PermissionError,
			title=_("Not Permitted"),
		)
	frappe.throw(
		_("You are not authorised to perform this action on this task. Contact the Task Owner or a project manager."),
		frappe.PermissionError,
		title=_("Not Permitted"),
	)
