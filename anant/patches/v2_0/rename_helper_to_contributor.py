"""Helper is now called Contributor, Task team is called Users and Ask for help is called
Collaboration. Field names and doctypes stay the same; only stored option values change."""

import frappe


def execute():
	frappe.db.sql("update `tabAnant Task Member` set member_role = 'Contributor' where member_role = 'Helper'")
	frappe.db.sql(
		"update `tabAnant Task Member` set joined_via = 'Collaboration' where joined_via = 'Help request'"
	)
	frappe.db.sql(
		"update `tabAnant Activity` set activity_type = 'Collaboration' where activity_type = 'Help request'"
	)
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	from anant.install import CUSTOM_FIELDS

	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)  # new labels: Users
	frappe.clear_cache(doctype="Task")
