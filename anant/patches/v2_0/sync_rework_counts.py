"""Fill the rework count from past review rounds that were sent back, and keep any rework counter
another app keeps on Task in step. Counts only ever go up."""

import frappe
from frappe.utils import cint


def execute():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	from anant.install import CUSTOM_FIELDS
	from anant.services.reviews import rework_fields

	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	frappe.clear_cache(doctype="Task")
	fields = rework_fields()
	sent_back = {
		r.task: cint(r.n)
		for r in frappe.get_all(
			"Anant Review Round",
			filters={"status": "Sent back"},
			fields=["task", {"COUNT": "*", "as": "n"}],
			group_by="task",
		)
	}
	names = set(sent_back)
	for f in fields[1:]:  # counts another app already keeps (e.g. from Anant v1)
		names.update(frappe.get_all("Task", filters={f: [">", 0]}, pluck="name"))
	for row in frappe.get_all("Task", filters={"name": ["in", list(names) or [""]]}, fields=["name", *fields]):
		target = max([sent_back.get(row.name, 0)] + [cint(row.get(f)) for f in fields])
		values = {f: target for f in fields if cint(row.get(f)) < target}
		if values:
			frappe.db.set_value("Task", row.name, values, update_modified=False)
