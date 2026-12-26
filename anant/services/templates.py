"""Inspection templates and readings, kept in the standard Quality Inspection records.

A template is a Quality Inspection Template whose "Anant inspection" field says Quality or Safety.
Its inspection points are the template's parameter rows (each a Quality Inspection Parameter),
with the standard acceptance criteria: an expected value, a numeric range or an acceptance
formula. Anant adds only what the standard rows do not have: the kind of answer (a reading, yes
or no, safe or not safe), the unit and whether the point must pass. The rules that plan a
template on a task (by Task Type, Project Type or Project) are a table on the template.

An inspection's readings are Quality Inspection Reading rows copied from the template, judged
with the same acceptance code the standard Quality Inspection uses. Anant adds "not applicable",
how serious a failed point is, a photo and remarks.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt

TEMPLATE = "Quality Inspection Template"
PARAMETER = "Quality Inspection Parameter"
KIND_FIELD = "anant_inspection_type"
KINDS = ("Quality", "Safety")
ANSWER_TYPES = ("Reading", "Yes or no", "Safe or not safe")
NOT_APPLICABLE = ("n/a", "na", "not applicable")

# what a check point carries from the template into the inspection
POINT_FIELDS = (
	"specification",
	"value",
	"numeric",
	"min_value",
	"max_value",
	"formula_based_criteria",
	"acceptance_formula",
	"parameter_group",
	"anant_answer_type",
	"anant_unit",
	"anant_required",
	"anant_inspection_level",
	"anant_verifying_party",
)


def kind_of_template(name: str | None) -> str | None:
	if not name:
		return None
	return frappe.db.get_value(TEMPLATE, name, KIND_FIELD) or None


def templates(kinds=KINDS, enabled_only: bool = True, names=None) -> list:
	filters = {KIND_FIELD: ["in", list(kinds) or [""]]}
	if enabled_only:
		filters["anant_disabled"] = 0
	if names is not None:
		filters["name"] = ["in", list(names) or [""]]
	return frappe.get_all(
		TEMPLATE,
		filters=filters,
		fields=["name", f"{KIND_FIELD} as check_type", "anant_disabled", "anant_description as description", "modified"],
		order_by=f"{KIND_FIELD} asc, name asc",
	)


def ensure_parameter(text: str, create: bool = True) -> str:
	"""The Quality Inspection Parameter for a check point, made when it is new (unless create is
	off, for a dry run)."""
	text = (text or "").strip()[:140]
	if not text:
		frappe.throw(_("Inspection point name is required."))
	if create and not frappe.db.exists(PARAMETER, text):
		frappe.get_doc({"doctype": PARAMETER, "parameter": text}).insert(ignore_permissions=True)
	return text


def point_row(point: dict, create: bool = True) -> dict:
	"""A template parameter row from a check point written the simple way: check_point,
	answer_type, expected_value, min_value, max_value, unit, required."""
	answer = point.get("answer_type") or "Reading"
	row = {
		"specification": ensure_parameter(point.get("check_point") or point.get("specification"), create),
		"anant_answer_type": answer,
		"anant_unit": point.get("unit") or "",
		"anant_required": cint(point.get("required", 1)),
		"anant_inspection_level": point.get("inspection_level") or point.get("anant_inspection_level") or "",
		"anant_verifying_party": point.get("verifying_party") or point.get("anant_verifying_party") or "",
		"value": point.get("expected_value") or "",
	}
	if answer == "Yes or no":
		row["value"] = row["value"] or "Yes"
	elif answer == "Safe or not safe":
		row["value"] = "Safe"
	else:
		low, high = point.get("min_value"), point.get("max_value")
		if low == 0 and high == 0:
			low = high = None  # both left empty (stored as 0): no limits, not "must be exactly 0"
		row.update(range_criteria(low, high))
	return row


def range_criteria(low, high) -> dict:
	"""Standard acceptance criteria for a reading between low and high, either of which may be
	missing. A two-sided range uses the numeric minimum and maximum; one bound alone becomes an
	acceptance formula, since the standard range needs both."""
	low = None if low in (None, "") else flt(low)
	high = None if high in (None, "") else flt(high)
	if low is None and high is None:
		return {"numeric": 0}
	if low is not None and high is not None and high == 0 and low > 0:
		high = None  # min 5 with max left empty (an empty number is stored as 0)
	if low is not None and high is not None:
		return {"numeric": 1, "min_value": low, "max_value": high}
	formula = f"reading_1 >= {low}" if low is not None else f"reading_1 <= {high}"
	return {
		"numeric": 1,
		"min_value": low or 0,
		"max_value": high or 0,
		"formula_based_criteria": 1,
		"acceptance_formula": formula,
	}


def make_template(
	name: str, kind: str, points: list[dict], description: str = "", enabled: int = 1, rules=None, insert: bool = True
):
	"""A Quality Inspection Template for Anant, with its check points (not yet saved when insert
	is off)."""
	if kind not in KINDS:
		frappe.throw(_("Inspection type must be Quality or Safety."))
	doc = frappe.get_doc(
		{
			"doctype": TEMPLATE,
			"quality_inspection_template_name": name,
			KIND_FIELD: kind,
			"anant_disabled": 0 if cint(enabled) else 1,
			"anant_description": description or "",
			"item_quality_inspection_parameter": [point_row(p, create=insert) for p in points],
			"anant_rules": rules or [],
		}
	)
	if insert:
		doc.insert(ignore_permissions=True)
	return doc


def reading_from_answer(point: dict, answer: str | None, result: str | None, create: bool = True, **extra) -> dict:
	"""A Quality Inspection Reading row for a point answered elsewhere (an import): the point's
	criteria, the answer and its result (Pass, Fail or Not applicable)."""
	row = frappe._dict(point_row(point, create=create))
	row.reading_value = answer
	row.status = {"Pass": "Accepted", "Fail": "Rejected"}.get(result or "")
	row.anant_not_applicable = 1 if result == "Not applicable" else 0
	if answer and row.get("numeric"):
		number = _number(answer)
		row.reading_1 = _as_reading(number) if number is not None else None
	row.update(extra)
	return row


def validate_template(doc, method=None):
	"""Quality Inspection Template validate hook: Anant's own rules for its templates."""
	kind = doc.get(KIND_FIELD)
	if not kind:
		return
	for row in doc.get("item_quality_inspection_parameter") or []:
		answer = row.get("anant_answer_type") or "Reading"
		if answer == "Safe or not safe" and kind != "Safety":
			frappe.throw(
				_("Row {0}: The \"Safe or not safe\" response type applies only to safety templates.").format(row.idx)
			)
		if answer == "Safe or not safe":
			row.value = "Safe"
		elif answer == "Yes or no" and not row.value:
			row.value = "Yes"


def reading_rows(template: str) -> list[dict]:
	"""The template's check points as Quality Inspection Reading rows for a new inspection."""
	tpl = frappe.get_doc(TEMPLATE, template)
	return [{f: row.get(f) for f in POINT_FIELDS} for row in tpl.item_quality_inspection_parameter]


# ---------------------------------------------------------------- judging a reading


class _Standard:
	"""The standard Quality Inspection's own acceptance code, used on a single reading row."""

	def __init__(self):
		from erpnext.stock.doctype.quality_inspection.quality_inspection import QualityInspection

		self._qi = QualityInspection

	def judge(self, row) -> str:
		if cint(row.formula_based_criteria) and row.acceptance_formula:
			self._qi.set_status_based_on_acceptance_formula(self, row)
		else:
			self._qi.set_status_based_on_acceptance_values(self, row)
		return row.status

	def __getattr__(self, name):
		attr = getattr(self._qi, name)
		return attr.__get__(self) if callable(attr) else attr


def _number(text: str) -> float | None:
	"""The number at the start of a reading: "0.4mm", "0.4 mm" and "1,200" all read."""
	match = re.match(r"^\s*([+-]?\d[\d,]*(?:\.\d+)?|[+-]?\.\d+)", text or "")
	return float(match.group(1).replace(",", "")) if match else None


def _as_reading(number: float) -> str:
	"""A number written the way the standard readings expect it in this user's number format."""
	from erpnext.stock.doctype.quality_inspection.quality_inspection import (
		get_reading_number_format,
		get_reading_separators,
	)

	decimal_str, _comma = get_reading_separators(get_reading_number_format())
	return repr(number).replace(".", decimal_str) if decimal_str != "." else repr(number)


def answered(row) -> bool:
	return bool(row.get("status") or cint(row.get("anant_not_applicable")))


def evaluate(row) -> str | None:
	"""Judge one reading row from its answer (reading_value). Sets status (Accepted or Rejected)
	and anant_not_applicable, and returns the status; None when there is no answer yet or the
	point does not apply."""
	value = (row.get("reading_value") or "").strip()
	row.anant_not_applicable = 0
	row.status = None
	row.reading_1 = None
	if not value:
		return None
	low = value.lower()
	if low in NOT_APPLICABLE:
		row.anant_not_applicable = 1
		return None
	answer = row.get("anant_answer_type") or "Reading"
	if answer in ("Safe or not safe", "Yes or no"):
		expected = (row.get("value") or ("Safe" if answer == "Safe or not safe" else "Yes")).strip().lower()
		row.status = "Accepted" if low == expected else "Rejected"
		return row.status
	if cint(row.get("numeric")):
		number = _number(value)
		if number is None:
			row.status = "Rejected"
			return row.status
		row.reading_1 = _as_reading(number)
		return _Standard().judge(row)
	if row.get("value"):
		row.status = "Accepted" if low == row.value.strip().lower() else "Rejected"
		return row.status
	row.status = "Accepted"
	return row.status


def result_label(row) -> str:
	"""Pass, Fail, Not applicable or "" for screens and certificates."""
	if cint(row.get("anant_not_applicable")):
		return "Not applicable"
	return {"Accepted": "Pass", "Rejected": "Fail"}.get(row.get("status") or "", "")


def expected_text(row) -> str:
	"""What a point expects, in words: "Safe", "Yes", "75 to 125 mm", "At least 1 megohm"."""
	answer = row.get("anant_answer_type") or "Reading"
	if answer == "Safe or not safe":
		return _("Safe")
	if answer == "Yes or no":
		return _(row.get("value") or "Yes")
	unit = f" {row.anant_unit}" if row.get("anant_unit") else ""
	if cint(row.get("formula_based_criteria")):
		match = re.match(r"^\s*reading_1\s*(>=|<=)\s*(-?[\d.]+)\s*$", row.get("acceptance_formula") or "")
		if match:
			number = match.group(2).rstrip("0").rstrip(".") if "." in match.group(2) else match.group(2)
			return (_("At least {0}") if match.group(1) == ">=" else _("At most {0}")).format(number) + unit
		return row.get("acceptance_formula") or ""
	if cint(row.get("numeric")):
		return _("{0} to {1}").format(frappe.format(row.min_value), frappe.format(row.max_value)) + unit
	return row.get("value") or ""


def point_view(row) -> dict:
	"""One reading row in the words Anant's screens use."""
	return {
		"idx": row.get("idx"),
		"check_point": row.get("specification"),
		"answer_type": row.get("anant_answer_type") or "Reading",
		"expected_value": row.get("value") if not cint(row.get("formula_based_criteria")) else row.get("acceptance_formula"),
		"min_value": row.get("min_value"),
		"max_value": row.get("max_value"),
		"unit": row.get("anant_unit"),
		"required": cint(row.get("anant_required")),
		"inspection_level": row.get("anant_inspection_level") or "",
		"verifying_party": row.get("anant_verifying_party") or "",
		"reading": row.get("reading_value"),
		"result": result_label(row),
		"severity": row.get("anant_severity"),
		"photo": row.get("anant_photo"),
		"remarks": row.get("anant_remarks"),
		"expected_text": expected_text(row),
	}


def anant_reading(row) -> dict:
	"""Jinja helper for the certificates: one reading in the words the certificate uses."""
	return frappe._dict(point_view(row))


# what save_readings takes from a screen, and the reading field it goes to
ANSWER_FIELDS = {"reading": "reading_value", "remarks": "anant_remarks", "photo": "anant_photo", "severity": "anant_severity"}
