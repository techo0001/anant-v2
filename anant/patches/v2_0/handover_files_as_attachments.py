"""A hand over's documents and images are its attachments now (the sidebar's standard files),
not a table of their own. The files were already attached to the hand over; this drops the
table's field marker from them, so they show as ordinary attachments, and the table goes."""

import frappe


def execute():
	frappe.db.set_value(
		"File",
		{"attached_to_doctype": "Anant Handover", "attached_to_field": "files"},
		"attached_to_field",
		None,
		update_modified=False,
	)
	if frappe.db.exists("DocType", "Anant Handover File"):
		frappe.delete_doc("DocType", "Anant Handover File", ignore_missing=True, force=True)
