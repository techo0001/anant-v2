"""The Workflows tab of Anant Settings: which Task workflow is in use, what each of its states
means to Anant, and switching to another one. Workflows are built and edited in the Workflow
builder; this only reads them and switches the live one. Every method needs write on Anant
Settings (setting Anant up)."""

import frappe

from anant.constants import CAN_SETUP
from anant.services import workflows
from anant.services.access import require_any_access

STATE_KEYS = (
	"name",
	"color",
	"roles",
	"open_review",
	"final_level",
	"is_closed",
	"is_cancelled",
	"is_rework",
	"checks_must_pass",
	"meaning",
	"flow_index",
	"reachable",
	"leads_to",
)


def _guard():
	require_any_access(CAN_SETUP)


@frappe.whitelist(methods=["GET"])
def workflow_state():
	"""Every Task workflow with its states, what each state means to Anant and who acts in it."""
	_guard()
	wfs = workflows.task_workflows()
	needs_review = []
	for wf in wfs:
		doc = frappe.get_cached_doc("Workflow", wf.name)
		wf.loaded = workflows.has_meanings(doc)
		wf.broken = workflows.broken_conditions(doc)
		wf.states = [{k: m[k] for k in STATE_KEYS} for m in workflows.states_meta(None, wf.name)]
		wf.unset = sum(1 for m in wf.states if not m["meaning"]) if wf.loaded else 0
		if wf.is_active and (wf.unset or wf.broken):
			needs_review.append(wf.name)
	return {
		"workflows": wfs,
		"active_workflow": workflows.active_workflow(),
		"needs_review": needs_review,
	}


@frappe.whitelist(methods=["POST"])
def make_working_copy(workflow: str):
	"""Copy a Task workflow without the steps that cannot run on this site."""
	_guard()
	return workflows.working_copy(workflow)


@frappe.whitelist(methods=["GET"])
def switch_preview(workflow: str):
	"""What enabling a workflow would do to open tasks, and what stops it from being used."""
	_guard()
	return workflows.switch_preview(workflow)


@frappe.whitelist(methods=["POST"])
def enable_workflow(workflow: str, state_mapping: str | dict | None = None):
	"""Switch to a workflow, moving open tasks from states it does not have as asked."""
	_guard()
	mapping = frappe.parse_json(state_mapping) if isinstance(state_mapping, str) and state_mapping else (state_mapping or {})
	return workflows.enable_workflow(workflow, mapping or None)


@frappe.whitelist(methods=["GET"])
def task_reminders():
	"""The due today and overdue reminders, and whether each is on."""
	_guard()
	from anant.services import sla

	return sla.reminder_status()


@frappe.whitelist(methods=["POST"])
def set_task_reminder(name: str, enabled: int):
	"""Switch one of the two task reminders on or off (its Notification's own Enabled)."""
	_guard()
	from anant.services import sla

	sla.switch_reminder(name, bool(int(enabled)))
	return sla.reminder_status()


@frappe.whitelist(methods=["GET"])
def connected_apps():
	"""Each connected Techo app: installed or not, and whether both sides allow the link."""
	_guard()
	from anant.services import connected_apps as apps

	return apps.status()


@frappe.whitelist(methods=["POST"])
def sync_connected_apps():
	"""Sync now: catch up both sides of every connected app that is switched on, in the background."""
	_guard()
	from anant.services import connected_apps as apps

	return apps.sync_now()
