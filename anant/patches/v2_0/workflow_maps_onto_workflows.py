"""Anant reads what each workflow state means straight from the workflow (Workflow builder: Meaning
in Anant, Review level name, Tell managers, Reason needed). The Anant Workflow Map copies go.

Each all-companies map is written onto its workflow first (the meanings, the steps listed as
asking for changes, and whether to show the flaw-check advice), so nothing a site set up is lost.
Settings made for one company only cannot live on a workflow; they are listed in the activity log
(use step conditions such as doc.company == "..." in the Workflow builder for company paths).
The Setup Wizard page goes too: its choices are made in the standard screens."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

MAP, ROW = "Anant Workflow Map", "Anant Workflow Map State"


def execute():
	from anant.install import CUSTOM_FIELDS

	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	frappe.clear_cache(doctype="Workflow")
	if frappe.db.table_exists(MAP) and frappe.db.table_exists(ROW):
		move_maps()
	for doctype in (ROW, MAP):
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
	if frappe.db.exists("Page", "anant-setup-wizard"):
		frappe.delete_doc("Page", "anant-setup-wizard", ignore_missing=True, force=True)
	frappe.clear_cache()


def move_maps():
	from anant.services import activity, workflows

	columns = set(frappe.db.get_table_columns(MAP))
	fields = [c for c in ("name", "workflow", "company", "changes_actions", "flaw_check_enabled") if c in columns]
	for m in frappe.db.sql(f"select {', '.join(f'`{f}`' for f in fields)} from `tab{MAP}`", as_dict=True):  # nosec
		if not m.workflow or not frappe.db.exists("Workflow", m.workflow):
			continue
		if m.get("company"):
			activity.log(
				None,
				"Setup",
				frappe._(
					"The settings {0} had for {1} only were removed: a workflow now means the same for every company. Use step conditions in the Workflow builder for company paths."
				).format(m.workflow, m.company),
			)
			continue
		rows = frappe.db.sql(f"select * from `tab{ROW}` where `parent` = %s order by `idx`", m.name, as_dict=True)  # nosec
		if rows:
			wf_map = workflows.build_map(m.workflow, [dict(r) for r in rows])
			workflows.write_meanings(wf_map, m.get("changes_actions") or None)
		if "flaw_check_enabled" in m and frappe.get_meta("Workflow").has_field("anant_check_flaws"):
			frappe.db.set_value("Workflow", m.workflow, "anant_check_flaws", m.flaw_check_enabled or 0, update_modified=False)
		frappe.clear_document_cache("Workflow", m.workflow)
	workflows.clear_meta_cache()
