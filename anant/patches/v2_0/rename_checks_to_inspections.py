"""Quality and safety checks are now called inspections. Runs before the doctypes are synced, so the
existing records, their tables and every link to them move to the new names instead of new, empty
doctypes being made next to the old ones.

Frappe's rename also updates every Link to these doctypes (Task links, Quality Action, ToDo,
File, Notification Log, DocShare, Comment, Version, Print Format, permissions). Field names do not
change, so workflow conditions and reports that read them keep working."""

import frappe

DOCTYPES = (
	# child tables first, so their parents are renamed with the new table names in place
	("Anant Check Reading", "Anant Inspection Reading"),
	("Anant Check Template Item", "Anant Inspection Template Item"),
	("Anant Check Template Rule", "Anant Inspection Template Rule"),
	("Anant Check Template", "Anant Inspection Template"),
	("Anant Quality Check", "Anant Quality Inspection"),
	("Anant Safety Check", "Anant Safety Inspection"),
)
PAGES = ("anant-quality-checks", "anant-safety-checks")


def execute():
	for old, new in DOCTYPES:
		if not frappe.db.exists("DocType", old):
			continue
		if frappe.db.exists("DocType", new):
			frappe.log_error(
				title="Anant: inspection rename skipped",
				message=f"Both {old} and {new} exist, so {old} was not renamed. Move its records by hand.",
			)
			continue
		frappe.rename_doc("DocType", old, new, force=True, show_alert=False)
	# the pages are new files under new names; the old ones would stay in the Desk as empty pages
	for page in PAGES:
		if frappe.db.exists("Page", page):
			frappe.delete_doc("Page", page, ignore_permissions=True, force=True)
	frappe.clear_cache()
