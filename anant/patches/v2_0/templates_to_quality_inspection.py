"""Inspection templates and readings move to the standard Quality Inspection records.

Each Anant Inspection Template becomes a Quality Inspection Template marked for Anant (Quality or
Safety), its check points become the template's parameters with the same acceptance criteria, and
its rules move with it. Every inspection's readings become Quality Inspection Reading rows with
the same answers, results, photos and remarks. Inspections keep pointing at their template (a
template whose name a stock template already uses gets "(Anant)" after it). The old doctypes go.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

OLD_TEMPLATE = "Anant Inspection Template"
OLD_ITEM = "Anant Inspection Template Item"
OLD_READING = "Anant Inspection Reading"
CHECKS = ("Anant Quality Inspection", "Anant Safety Inspection")
RESULT = {"Pass": "Accepted", "Fail": "Rejected"}


def execute():
	if not frappe.db.table_exists(OLD_TEMPLATE):
		return
	from anant.install import CUSTOM_FIELDS

	# the fields Anant adds to the standard templates and readings, before anything is copied
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	renamed = move_templates()
	for doctype in CHECKS:
		for old, new in renamed.items():
			if old != new:
				frappe.db.set_value(doctype, {"template": old}, "template", new, update_modified=False)
	move_readings()
	for doctype in (OLD_READING, OLD_ITEM, OLD_TEMPLATE):
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
	frappe.clear_cache()


def move_templates() -> dict:
	from anant.services import templates

	renamed = {}
	old = frappe.db.sql(f"select * from `tab{OLD_TEMPLATE}`", as_dict=True)  # nosec
	for tpl in old:
		kind = tpl.check_type if tpl.check_type in templates.KINDS else "Quality"
		target = tpl.name
		if frappe.db.exists(templates.TEMPLATE, target) and templates.kind_of_template(target) != kind:
			target = f"{tpl.name} (Anant)"
		renamed[tpl.name] = target
		if not frappe.db.exists(templates.TEMPLATE, target):
			items = frappe.db.sql(
				f"select * from `tab{OLD_ITEM}` where `parent` = %s order by `idx`", tpl.name, as_dict=True
			)  # nosec
			templates.make_template(
				target,
				kind,
				[
					{
						"check_point": i.check_point,
						"answer_type": i.answer_type,
						"expected_value": i.expected_value,
						"min_value": i.min_value,
						"max_value": i.max_value,
						"unit": i.unit,
						"required": i.required,
					}
					for i in items
					if i.check_point
				],
				tpl.description or "",
				tpl.enabled,
			)
		frappe.db.sql(
			"""update `tabAnant Inspection Template Rule`
			set `parent` = %s, `parenttype` = %s, `parentfield` = 'anant_rules'
			where `parent` = %s and `parenttype` = %s""",
			(target, templates.TEMPLATE, tpl.name, OLD_TEMPLATE),
		)
	return renamed


def move_readings():
	from anant.services import templates

	if not frappe.db.table_exists(OLD_READING):
		return
	rows = frappe.db.sql(
		f"select * from `tab{OLD_READING}` where `parenttype` in %s order by `parent`, `idx`",  # nosec
		(CHECKS,),
		as_dict=True,
	)
	done = set(
		frappe.get_all(
			"Quality Inspection Reading", filters={"parenttype": ["in", list(CHECKS)]}, pluck="parent", distinct=True
		)
	)
	for r in rows:
		if r.parent in done or not r.check_point:
			continue
		point = templates.point_row(
			{
				"check_point": r.check_point,
				"answer_type": r.answer_type,
				"expected_value": r.expected_value,
				"min_value": r.min_value,
				"max_value": r.max_value,
				"unit": r.unit,
				"required": r.required,
			}
		)
		reading = frappe.get_doc(
			{
				"doctype": "Quality Inspection Reading",
				"parent": r.parent,
				"parenttype": r.parenttype,
				"parentfield": "readings",
				"idx": r.idx,
				**point,
				"reading_value": r.reading,
				"status": RESULT.get(r.result),
				"anant_not_applicable": 1 if r.result == "Not applicable" else 0,
				"anant_severity": r.severity,
				"anant_photo": r.photo,
				"anant_remarks": r.remarks,
				"owner": r.owner,
				"creation": r.creation,
				"modified": r.modified,
				"modified_by": r.modified_by,
			}
		)
		if r.reading and point.get("numeric"):
			number = templates._number(r.reading)
			reading.reading_1 = templates._as_reading(number) if number is not None else None
		reading.db_insert()
