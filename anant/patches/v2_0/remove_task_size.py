"""Task size is no longer used. Remove its field from Task (the database column is left as it is)."""

import frappe


def execute():
	name = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": "anant_task_size"})
	if name:
		frappe.db.delete("Custom Field", {"name": name})
	frappe.db.delete("Property Setter", {"doc_type": "Task", "field_name": "anant_task_size"})
	frappe.clear_cache(doctype="Task")
