"""Anant Quality Plan is now called Quality Plan. Runs before the doctypes are synced, so the existing
plans, their tables and every link to them (inspections, templates, the menu, files, comments, history)
move to the new names instead of new, empty doctypes being made next to the old ones."""

import frappe

from anant.install import check_quality_plan_name

DOCTYPES = (
	# child tables first, so their parent is renamed with the new table names in place
	("Anant Quality Plan Point", "Quality Plan Point"),
	("Anant Quality Plan Template Link", "Quality Plan Template Link"),
	("Anant Quality Plan", "Quality Plan"),
)


def execute():
	check_quality_plan_name()
	for old, new in DOCTYPES:
		if frappe.db.exists("DocType", old) and not frappe.db.exists("DocType", new):
			frappe.rename_doc("DocType", old, new, force=True, show_alert=False)
	frappe.clear_cache()
