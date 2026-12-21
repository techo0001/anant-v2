"""The Reports page is replaced by four standard Script Reports (Task Delivery, Project Summary,
Inspection Results, Time in State), and Anant's notifications can now go by email.

This removes the old page and any links to it a site's own copy of the workspace or sidebar still
holds, switches Email notifications on in Anant Settings, and ticks Anant under Email
notifications for everyone (anyone can untick it in their own Notification Settings)."""

import frappe


def execute():
	# delete_doc on a Page is refused outside developer mode, so remove its rows directly
	frappe.db.delete("Has Role", {"parenttype": "Page", "parent": "anant-reports"})
	frappe.db.delete("Page", {"name": "anant-reports"})
	frappe.db.delete("Workspace Shortcut", {"parenttype": "Workspace", "link_to": "anant-reports", "type": "Page"})
	frappe.db.delete("Workspace Link", {"parenttype": "Workspace", "link_to": "anant-reports", "link_type": "Page"})
	if frappe.db.exists("DocType", "Sidebar Item"):
		frappe.db.delete("Sidebar Item", {"parenttype": "Sidebar", "link_to": "anant-reports", "link_type": "Page"})

	from anant.install import email_anant_notifications

	if frappe.get_meta("Anant Settings").has_field("email_notifications"):
		frappe.db.set_single_value("Anant Settings", "email_notifications", 1)
	email_anant_notifications()
	frappe.clear_cache()
