"""Anant Setup moved into Anant Settings (Workflows, Features, Companies and Connections tabs).
Take the old page away, with any shortcut or sidebar link a site made to it."""

import frappe


def execute():
	frappe.delete_doc("Page", "anant-setup", ignore_missing=True, force=True)
	for doctype, field in (
		("Workspace Shortcut", "link_to"),
		("Workspace Link", "link_to"),
		("Workspace Sidebar Item", "link_to"),
		("Sidebar Item", "link_to"),
	):
		if frappe.db.table_exists(doctype):
			frappe.db.delete(doctype, {field: "anant-setup"})
