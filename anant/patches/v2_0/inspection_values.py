"""After the inspection doctypes were renamed (rename_checks_to_inspections): the values sites keep
that still say "check", and Anant's own ready-made workflow.

- Duty names in Anant Settings, inspection statuses, activity types and the "Checks" meaning on
  workflow states.
- Anant's ready-made workflow "Anant With Review and Checks" becomes "Anant With Review and
  Inspections", its "Checks Pending" state "Inspection Pending" and its "Send for Checks" step
  "Send for Inspection". Tasks in that state move with it. A customer's own workflow is never
  touched, even one that uses the same state name."""

import frappe

DUTY_NAMES = {
	"Carry out quality checks": "Carry out quality inspections",
	"Carry out safety checks": "Carry out safety inspections",
	"Manage quality checks": "Manage quality inspections",
	"Manage safety checks": "Manage safety inspections",
}
ACTIVITY = {"Quality check": "Quality inspection", "Safety check": "Safety inspection"}
OLD_WF, NEW_WF = "Anant With Review and Checks", "Anant With Review and Inspections"
OLD_STATE, NEW_STATE = "Checks Pending", "Inspection Pending"
OLD_ACTION, NEW_ACTION = "Send for Checks", "Send for Inspection"


def _replace(doctype: str, field: str, mapping: dict):
	if not frappe.db.table_exists(doctype):
		return
	for old, new in mapping.items():
		frappe.db.sql(f"update `tab{doctype}` set `{field}` = %s where `{field}` = %s", (new, old))  # nosec


def execute():
	_replace("Anant Duty Role", "duty", DUTY_NAMES)
	_replace("Anant Activity", "activity_type", ACTIVITY)
	for doctype in ("Anant Quality Inspection", "Anant Safety Inspection"):
		_replace(doctype, "status", {"Re-checked": "Re-inspected"})
	if frappe.get_meta("Workflow Document State").has_field("anant_meaning"):
		_replace("Workflow Document State", "anant_meaning", {"Checks": "Inspections"})
	rename_template_workflow()
	from anant.services.access import clear_cache

	clear_cache()
	frappe.clear_cache()


def rename_template_workflow():
	if not frappe.db.exists("Workflow", OLD_WF) or frappe.db.exists("Workflow", NEW_WF):
		return
	wf = frappe.get_doc("Workflow", OLD_WF)
	if frappe.get_meta("Workflow").has_field("anant_template") and not wf.get("anant_template"):
		return  # a customer made a workflow with this name: theirs to name
	for name, model in ((NEW_STATE, OLD_STATE), (NEW_ACTION, None)):
		doctype = "Workflow State" if model else "Workflow Action Master"
		if not frappe.db.exists(doctype, name):
			values = {"doctype": doctype}
			if model:
				values.update(workflow_state_name=name, style=frappe.db.get_value("Workflow State", model, "style") or "")
			else:
				values.update(workflow_action_name=name)
			frappe.get_doc(values).insert(ignore_permissions=True)
	# this workflow's own rows only; another workflow using "Checks Pending" keeps it
	for row in wf.states:
		if row.state == OLD_STATE:
			frappe.db.set_value("Workflow Document State", row.name, "state", NEW_STATE, update_modified=False)
	for row in wf.transitions:
		values = {}
		if row.state == OLD_STATE:
			values["state"] = NEW_STATE
		if row.next_state == OLD_STATE:
			values["next_state"] = NEW_STATE
		if row.action == OLD_ACTION:
			values["action"] = NEW_ACTION
		if values:
			frappe.db.set_value("Workflow Transition", row.name, values, update_modified=False)
	for m in frappe.get_all("Anant Workflow Map", filters={"workflow": OLD_WF}, pluck="name"):
		frappe.db.sql(
			"update `tabAnant Workflow Map State` set workflow_state = %s where parent = %s and workflow_state = %s",
			(NEW_STATE, m, OLD_STATE),
		)
		changes = frappe.db.get_value("Anant Workflow Map", m, "changes_actions")
		if changes and OLD_ACTION in changes:
			frappe.db.set_value("Anant Workflow Map", m, "changes_actions", changes.replace(OLD_ACTION, NEW_ACTION))
	# tasks in the old state move with it, while this is the workflow in use
	if wf.is_active:
		field = wf.workflow_state_field or "workflow_state"
		if frappe.db.has_column("Task", field):
			frappe.db.sql(f"update `tabTask` set `{field}` = %s where `{field}` = %s", (NEW_STATE, OLD_STATE))  # nosec
	frappe.clear_document_cache("Workflow", OLD_WF)
	frappe.rename_doc("Workflow", OLD_WF, NEW_WF, force=True, show_alert=False)
	rename_maps()
	# the map remembers the workflow as it was mapped; take the renamed one as the mapped one
	from anant.services.workflows import fingerprint

	for m in frappe.get_all("Anant Workflow Map", filters={"workflow": NEW_WF}, pluck="name"):
		frappe.db.set_value("Anant Workflow Map", m, "fingerprint", fingerprint(NEW_WF), update_modified=False)
	frappe.cache.hdel("workflow", "Task")


def rename_maps():
	"""Workflow maps are named after their workflow ("<workflow> - All companies")."""
	for name in frappe.get_all("Anant Workflow Map", filters={"name": ["like", f"{OLD_WF} - %"]}, pluck="name"):
		new = NEW_WF + name[len(OLD_WF) :]
		if not frappe.db.exists("Anant Workflow Map", new):
			frappe.rename_doc("Anant Workflow Map", name, new, force=True, show_alert=False)
