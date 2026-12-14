"""Requests for more time are approved through a standard Workflow.

The approval steps a company had in Anant Company Settings become the workflow's states and
transitions for that company (a project manager step: the roles that decide; a role step: that
role; a user step: that person), and every other company gets one step: the roles that decide.
Open requests carry on at the step they were waiting on; finished ones keep who decided and
their notes."""

import frappe

STEP_TABLE = "Anant Approval Step"


def execute():
	from anant.constants import CAN_DECIDE
	from anant.install import setup_request_read_access
	from anant.services import extension_flow
	from anant.services.access import roles_with

	chains = {}
	steps_of = {}
	if frappe.db.table_exists(STEP_TABLE):
		deciders = sorted(roles_with(CAN_DECIDE))
		for r in frappe.db.sql(
			f"select * from `tab{STEP_TABLE}` order by `parent`, `step_no`, `idx`", as_dict=True
		):  # nosec
			if r.parenttype == "Anant Company Settings":
				step = {"label": r.label or r.approver_role or r.approver_user or "Project manager"}
				if r.approver_type == "User" and r.approver_user:
					step["user"] = r.approver_user
				elif r.approver_type == "Role" and r.approver_role:
					step["roles"] = [r.approver_role]
				else:
					step["roles"] = deciders
				chains.setdefault(r.parent, []).append(step)
			elif r.parenttype == "Anant Deadline Extension":
				steps_of.setdefault(r.parent, []).append(r)
	# one step for the project manager is what every company got anyway
	chains = {c: s for c, s in chains.items() if not (len(s) == 1 and "user" not in s[0] and s[0]["roles"] == deciders)}
	extension_flow.setup_workflow(chains or None)
	setup_request_read_access()
	columns = set(frappe.db.get_table_columns("Anant Deadline Extension"))
	for ext in frappe.get_all("Anant Deadline Extension", fields=["name", "status", "company"]):
		state = ext.status
		steps = steps_of.get(ext.name, [])
		if ext.status == "Waiting for approval" and "current_step" in columns:
			current = frappe.db.sql(
				"select `current_step` from `tabAnant Deadline Extension` where `name` = %s", ext.name
			)[0][0]
			chain = chains.get(ext.company) or []
			if chain and current and current > 1 and current <= len(chain):
				state = f"{chain[current - 1]['label']} ({ext.company})"
		decided = [s for s in steps if s.decision]
		values = {"workflow_state": state}
		if decided:
			values["decided_by"] = decided[-1].decided_by
			values["decision_notes"] = "\n".join(s.notes for s in decided if s.notes) or None
		frappe.db.set_value("Anant Deadline Extension", ext.name, values, update_modified=False)
	if frappe.db.exists("DocType", STEP_TABLE):
		frappe.delete_doc("DocType", STEP_TABLE, ignore_missing=True, force=True)
