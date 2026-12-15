"""Review levels: number the review states of every stage map, repair a v1 working copy so its
engineer review can be reached again, and keep each project's v1 engineer-review setting."""

import frappe


def execute():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	from anant.install import CUSTOM_FIELDS
	from anant.services import levels

	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	frappe.clear_cache(doctype="Task")
	frappe.clear_cache(doctype="Project")

	# Projects that did not use the v1 engineer review keep going straight to the manager.
	if frappe.get_meta("Project").has_field("custom_anant_pe_review_enabled"):
		for name in frappe.get_all("Project", filters={"custom_anant_pe_review_enabled": ["!=", 1]}, pluck="name"):
			frappe.db.set_value("Project", name, "anant_skip_early_review", 1, update_modified=False)

	from anant.legacy.v1_workflow import repair_v1_copy

	repair_v1_copy()

	if not frappe.db.table_exists("Anant Workflow Map"):
		return  # maps are read from the workflows themselves now
	for name in frappe.get_all("Anant Workflow Map", pluck="name"):
		wf_map = frappe.get_doc("Anant Workflow Map", name)
		if not frappe.db.exists("Workflow", wf_map.workflow):
			continue
		review = [r for r in wf_map.states if r.open_review]
		if not review or all(r.review_level for r in review):
			continue
		rows = levels.detect(wf_map.workflow, [r.as_dict() for r in wf_map.states])
		by_state = {r["workflow_state"]: r for r in rows}
		for r in wf_map.states:
			new = by_state.get(r.workflow_state) or {}
			for field in ("review_level", "level_label", "final_level"):
				if new.get(field) is not None:
					r.db_set(field, new[field], update_modified=False)
