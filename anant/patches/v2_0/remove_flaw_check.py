"""The flaw check (advice about a workflow) is gone. Take away its switch on Workflow, "Show
Anant's advice about this workflow". Problems that stop a workflow being used are still checked
when it is enabled."""

import frappe


def execute():
	name = frappe.db.get_value("Custom Field", {"dt": "Workflow", "fieldname": "anant_check_flaws"})
	if name:
		frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	frappe.clear_cache(doctype="Workflow")
