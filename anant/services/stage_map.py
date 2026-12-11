"""The read model of Anant's stage maps: which workflow is live, the task's state, its map row
and its stage. It imports no other Anant service, so reviews, levels, checks and step rules can use
it without import cycles (audit F-15). workflows.py re-exports everything here for older callers.
"""

import frappe
from frappe.utils import cint

from anant.constants import (
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_IN_REVIEW,
	STAGE_NOT_STARTED,
	TASK_STATUS_STAGE,
)


def active_workflow() -> str | None:
	from frappe.model.workflow import get_workflow_name

	return get_workflow_name("Task") or None


def state_field() -> str | None:
	"""The Task field the active workflow keeps its state in, if that field exists.

	ERPNext lets each workflow name its own state field, and a site with no active workflow
	may have no state column on Task at all, so never assume "workflow_state".
	"""
	workflow = active_workflow()
	if not workflow:
		return None
	field = frappe.get_cached_value("Workflow", workflow, "workflow_state_field") or "workflow_state"
	if not frappe.get_meta("Task").has_field(field) or not frappe.db.has_column("Task", field):
		return None
	return field


def task_state(task) -> str | None:
	"""The task's current workflow state, or None when no workflow is active."""
	if not task:
		return None
	field = state_field()
	return task.get(field) if field else None


def get_map(company: str | None, workflow: str | None = None):
	"""The Active (or Needs review) map for this workflow and company, else the all-companies map."""
	workflow = workflow or active_workflow()
	if not workflow:
		return None
	for comp in ([company] if company else []) + [None]:
		name = frappe.db.get_value(
			"Anant Workflow Map",
			{
				"workflow": workflow,
				"company": comp or ["is", "not set"],
				"status": ["in", ["Active", "Needs review"]],
			},
			"name",
		)
		if name:
			return frappe.get_cached_doc("Anant Workflow Map", name)
	return None


def state_row(task, wf_map=None):
	"""The map row for the task's current workflow state, or None."""
	wf_map = wf_map if wf_map is not None else get_map(task.get("company"))
	state = task_state(task)
	if not wf_map or not state:
		return None
	for row in wf_map.states:
		if row.workflow_state == state:
			return row
	return None


def stage_for(task, wf_map=None) -> str:
	row = state_row(task, wf_map)
	if row:
		return row.stage
	if task_state(task) and (wf_map or get_map(task.get("company"))):
		# a state added to the workflow after it was mapped
		return STAGE_IN_PROGRESS
	stage = TASK_STATUS_STAGE.get(task.get("status") or "Open", STAGE_NOT_STARTED)
	if stage == STAGE_IN_PROGRESS and task.get("anant_stage") == STAGE_CHANGES:
		# ERPNext has no "changes needed" status: keep it while the task is still being worked on
		return STAGE_CHANGES
	return stage


FLAG_FIELDS = ("is_closed", "is_cancelled", "is_rework")


def _flag(row, key) -> bool:
	return bool(cint(row.get(key) if hasattr(row, "get") else getattr(row, key, 0)))


def derive_stage(row, is_start: bool | None = None) -> str:
	"""The Anant stage (kept for older reports and code) worked out from a map row's ticks."""
	if _flag(row, "is_cancelled"):
		return STAGE_CANCELLED
	if _flag(row, "is_closed"):
		return STAGE_DONE
	if _flag(row, "is_rework"):
		return STAGE_CHANGES
	if _flag(row, "open_review") or _flag(row, "checks_must_pass"):
		return STAGE_IN_REVIEW
	if _flag(row, "start_timer") or is_start is False:
		return STAGE_IN_PROGRESS
	return STAGE_NOT_STARTED


def flags_from_stage(stage: str | None) -> dict:
	"""The ticks a row gets from an older stage value (maps made before the ticks existed)."""
	return {
		"is_closed": int(stage == STAGE_DONE),
		"is_cancelled": int(stage == STAGE_CANCELLED),
		"is_rework": int(stage == STAGE_CHANGES),
	}


def _row_flags(row) -> dict:
	"""A row's ticks, filled from its stage when it has none (older maps)."""
	flags = {k: int(_flag(row, k)) for k in FLAG_FIELDS}
	if not any(flags.values()):
		flags = flags_from_stage(row.get("stage") if hasattr(row, "get") else None)
	return flags
