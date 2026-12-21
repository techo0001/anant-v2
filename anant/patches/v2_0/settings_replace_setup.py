"""Anant Setup is gone: its Workflows, Features and Companies parts are tabs of Anant Settings, and
the links to the standard screens are its Connections tab. Sample data, "Existing tasks" (the
background job still brings older tasks in on its own) and the workflow flaw check went with it.

This removes the Anant Setup page, the "Show Anant's advice about this workflow" field on
Workflow, and the Anant Setup shortcut a site may still hold in its own copy of the workspace.
A sample project made earlier stays: it is the site's own data now."""

import frappe


def execute():
	# delete_doc on a Page is refused outside developer mode, so remove its rows directly
	frappe.db.delete("Has Role", {"parenttype": "Page", "parent": "anant-setup"})
	frappe.db.delete("Page", {"name": "anant-setup"})
	name = frappe.db.get_value("Custom Field", {"dt": "Workflow", "fieldname": "anant_check_flaws"})
	if name:
		frappe.delete_doc("Custom Field", name, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.delete("Workspace Shortcut", {"parenttype": "Workspace", "link_to": "anant-setup", "type": "Page"})
	frappe.db.delete("Workspace Link", {"parenttype": "Workspace", "link_to": "anant-setup", "link_type": "Page"})
	if frappe.db.exists("DocType", "Sidebar Item"):
		frappe.db.delete("Sidebar Item", {"parenttype": "Sidebar", "link_to": "anant-setup", "link_type": "Page"})
	frappe.clear_cache()
