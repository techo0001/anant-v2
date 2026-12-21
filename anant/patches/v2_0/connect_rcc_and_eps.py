"""Anant connects with Techo RCC and Techo EPS (services/connected_apps.py).

Company rule: connected apps sync once installed, with a switch to stop it. This switches the two
new links on where nobody has set them yet (nothing happens while an app is not installed), and
stamps the quality marks EPS rules can read on tasks that are already done."""

import frappe

from anant.constants import STAGE_DONE
from anant.services.quality_marks import MARKS, marks


def execute():
	for field in ("sync_rcc", "sync_techo_eps"):
		if not frappe.get_meta("Anant Settings").has_field(field):
			continue
		if not frappe.db.sql("select 1 from tabSingles where doctype='Anant Settings' and field=%s", field):
			frappe.db.set_single_value("Anant Settings", field, 1)

	# patches run before after_migrate makes Anant's Task fields, so make the new ones first
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	from anant.install import CUSTOM_FIELDS

	create_custom_fields(
		{"Task": [f for f in CUSTOM_FIELDS["Task"] if f["fieldname"] in MARKS]}, ignore_validate=True
	)
	frappe.clear_cache(doctype="Task")
	meta = frappe.get_meta("Task")
	if not all(meta.has_field(f) for f in MARKS):
		return
	for t in frappe.get_all(
		"Task",
		filters={"anant_stage": STAGE_DONE},
		fields=["name", "anant_rework_count", "exp_end_date", "completed_on"],
	):
		frappe.db.set_value(
			"Task", t.name, marks(t.name, t.anant_rework_count, t.exp_end_date, t.completed_on), update_modified=False
		)
	frappe.clear_cache(doctype="Anant Settings")
