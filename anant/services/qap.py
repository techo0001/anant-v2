"""Quality Assurance Plan (QAP) lifecycle, Excel/CSV import, and template conversion.

Universal flow (industry-agnostic, 100% native ERPNext Quality Inspection Templates):
1. Vendor, Customer, or Internal QA authors an Anant Quality Plan (or imports rows from
   an uploaded .xlsx / .csv QAP sheet).
2. Plan moves Draft -> Submitted for Approval -> Approved (or Revision Requested -> revised).
3. On approval (or 1-click), Anant converts the approved QAP into standard ERPNext
   Quality Inspection Templates (split by Stage / Task Type when specified) using
   anant.services.templates.make_template() and disables superseded revision templates.
4. Standard Anant checks.plan_from_rules() then plans inspections automatically on tasks,
   carrying the QAP link and Hold/Witness multi-party sign-off requirements.
"""

import csv
import io

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from anant.constants import CAN_DECIDE, CAN_MANAGE_QUALITY, CAN_SETUP
from anant.services import checks, templates
from anant.services.access import require_any_access, user_can_access_project

QAP_DOCTYPE = "Anant Quality Plan"

INSPECTION_LEVELS = ("Review", "Witness", "Hold")
VERIFYING_PARTIES = (
	"Own Team",
	"Customer",
	"TPI",
	"Vendor",
	"Joint (Own + Customer)",
	"Joint (Own + TPI)",
	"Joint (Own + Customer + TPI)",
)
ANSWER_TYPES = ("Reading", "Yes or no")

PARTY_COMPONENTS = {
	"Own Team": ("Own Team",),
	"Customer": ("Customer",),
	"TPI": ("TPI",),
	"Vendor": ("Vendor",),
	"Joint (Own + Customer)": ("Own Team", "Customer"),
	"Joint (Own + TPI)": ("Own Team", "TPI"),
	"Joint (Own + Customer + TPI)": ("Own Team", "Customer", "TPI"),
}

SAMPLE_COLUMNS = (
	"Stage / Task Type",
	"Inspection Point",
	"Answer Type",
	"Expected Value",
	"Min",
	"Max",
	"Unit",
	"Required",
	"Inspection Level",
	"Verifying Party",
	"Reference Standard",
	"Remarks",
)

# Flexible header aliases so vendor / customer spreadsheets import cleanly without manual renaming
_HEADER_ALIASES = {
	"stage": "stage_task_type",
	"stage / task type": "stage_task_type",
	"stage_task_type": "stage_task_type",
	"task type": "stage_task_type",
	"task_type": "stage_task_type",
	"activity": "stage_task_type",
	"check point": "check_point",
	"checkpoint": "check_point",
	"inspection point": "check_point",
	"check_point": "check_point",
	"parameter": "check_point",
	"specification": "check_point",
	"test / check": "check_point",
	"description": "check_point",
	"answer type": "answer_type",
	"answer_type": "answer_type",
	"type": "answer_type",
	"expected": "expected_value",
	"expected value": "expected_value",
	"expected_value": "expected_value",
	"acceptance criteria": "expected_value",
	"criteria": "expected_value",
	"min": "min_value",
	"min value": "min_value",
	"min_value": "min_value",
	"minimum": "min_value",
	"max": "max_value",
	"max value": "max_value",
	"max_value": "max_value",
	"maximum": "max_value",
	"unit": "unit",
	"uom": "unit",
	"required": "required",
	"must pass": "required",
	"mandatory": "required",
	"level": "inspection_level",
	"inspection level": "inspection_level",
	"inspection_level": "inspection_level",
	"h/w/r": "inspection_level",
	"hold/witness": "inspection_level",
	"hwr": "inspection_level",
	"party": "verifying_party",
	"verifying party": "verifying_party",
	"verifying_party": "verifying_party",
	"inspector": "verifying_party",
	"witness": "verifying_party",
	"witness party": "verifying_party",
	"standard": "reference_standard",
	"reference standard": "reference_standard",
	"reference_standard": "reference_standard",
	"clause": "reference_standard",
	"remarks": "remarks",
	"notes": "remarks",
}

_LEVEL_MAP = {
	"h": "Hold",
	"hold": "Hold",
	"hp": "Hold",
	"hold point": "Hold",
	"w": "Witness",
	"witness": "Witness",
	"wp": "Witness",
	"witness point": "Witness",
	"r": "Review",
	"review": "Review",
	"rp": "Review",
	"review point": "Review",
	"d": "Review",
	"document review": "Review",
}

_PARTY_MAP = {
	"own": "Own Team",
	"own team": "Own Team",
	"internal": "Own Team",
	"internal team": "Own Team",
	"qa": "Own Team",
	"customer": "Customer",
	"client": "Customer",
	"owner": "Customer",
	"tpi": "TPI",
	"third party": "TPI",
	"third-party": "TPI",
	"third party inspector": "TPI",
	"vendor": "Vendor",
	"supplier": "Vendor",
	"manufacturer": "Vendor",
	"joint (own + customer)": "Joint (Own + Customer)",
	"own + customer": "Joint (Own + Customer)",
	"own+customer": "Joint (Own + Customer)",
	"joint (own + tpi)": "Joint (Own + TPI)",
	"own + tpi": "Joint (Own + TPI)",
	"own+tpi": "Joint (Own + TPI)",
	"joint (own + customer + tpi)": "Joint (Own + Customer + TPI)",
	"own + customer + tpi": "Joint (Own + Customer + TPI)",
	"all": "Joint (Own + Customer + TPI)",
}


def sample_csv_content() -> str:
	"""Return a ready-to-fill CSV template for QAP uploads."""
	buf = io.StringIO()
	writer = csv.writer(buf)
	writer.writerow(SAMPLE_COLUMNS)
	writer.writerow(
		[
			"",
			"Visual & dimensional inspection against approved drawing",
			"Yes or no",
			"Yes",
			"",
			"",
			"",
			"Yes",
			"Review",
			"Own Team",
			"ISO 9001",
			"Verify no surface damage or missing labels",
		]
	)
	writer.writerow(
		[
			"",
			"Insulation resistance test",
			"Reading",
			"",
			"100",
			"",
			"MOhm",
			"Yes",
			"Hold",
			"Joint (Own + Customer + TPI)",
			"IEC / IS Standard",
			"Mandatory hold point before dispatch / energization",
		]
	)
	return buf.getvalue()


def _normalize_header(raw) -> str | None:
	key = " ".join(str(raw or "").strip().lower().split())
	return _HEADER_ALIASES.get(key)


def _normalize_answer_type(raw, has_bounds: bool) -> str:
	val = (str(raw or "").strip().lower())
	if val in ("yes or no", "yes/no", "y/n", "boolean", "check", "pass/fail", "visual"):
		return "Yes or no"
	if val in ("reading", "numeric", "number", "measurement", "value"):
		return "Reading"
	return "Reading" if has_bounds else "Reading"


def _normalize_level(raw) -> str:
	val = " ".join(str(raw or "").strip().lower().split())
	return _LEVEL_MAP.get(val, "Review")


def _normalize_party(raw) -> str:
	val = " ".join(str(raw or "").strip().lower().split())
	return _PARTY_MAP.get(val, "Own Team")


def _normalize_required(raw) -> int:
	if raw in (None, ""):
		return 1
	val = str(raw).strip().lower()
	if val in ("0", "no", "n", "false", "optional"):
		return 0
	return 1


def _to_float_or_none(raw) -> float | None:
	if raw in (None, ""):
		return None
	text = str(raw).strip().replace(",", "")
	if not text:
		return None
	try:
		return flt(text)
	except Exception:
		return None


def _read_tabular_rows(file_bytes: bytes, filename: str) -> list[list]:
	lower = (filename or "").lower()
	if lower.endswith(".csv"):
		text = file_bytes.decode("utf-8-sig", errors="replace")
		return [list(r) for r in csv.reader(io.StringIO(text))]
	if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
		import openpyxl

		wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
		try:
			ws = wb.active
			return [list(row) for row in ws.iter_rows(values_only=True)]
		finally:
			wb.close()
	frappe.throw(_("Only .xlsx and .csv QAP files can be imported automatically."))


def parse_qap_rows(file_bytes: bytes, filename: str) -> tuple[list[dict], list[str]]:
	"""Parse an Excel (.xlsx) or CSV QAP sheet into Anant Quality Plan Point dicts."""
	raw_rows = _read_tabular_rows(file_bytes, filename)
	header_idx = None
	col_map: dict[int, str] = {}
	for idx, row in enumerate(raw_rows[:20]):
		mapped = {}
		for col_i, cell in enumerate(row):
			field = _normalize_header(cell)
			if field and field not in mapped.values():
				mapped[col_i] = field
		if "check_point" in mapped.values():
			header_idx = idx
			col_map = mapped
			break

	if header_idx is None:
		frappe.throw(
			_(
				"Could not find an 'Inspection Point' (or 'Check Point' / 'Parameter') column "
				"in the first 20 rows of {0}."
			).format(filename)
		)

	points: list[dict] = []
	warnings: list[str] = []
	for row_no, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
		if not any(cell not in (None, "") for cell in row):
			continue
		extracted = {
			field: (row[col_i] if col_i < len(row) else None) for col_i, field in col_map.items()
		}
		check_point = str(extracted.get("check_point") or "").strip()[:140]
		if not check_point:
			warnings.append(_("Row {0}: skipped because Inspection Point is blank.").format(row_no))
			continue

		min_val = _to_float_or_none(extracted.get("min_value"))
		max_val = _to_float_or_none(extracted.get("max_value"))
		has_bounds = min_val is not None or max_val is not None
		answer_type = _normalize_answer_type(extracted.get("answer_type"), has_bounds)
		expected_val = str(extracted.get("expected_value") or "").strip()
		if answer_type == "Yes or no" and not expected_val:
			expected_val = "Yes"

		points.append(
			{
				"stage_task_type": str(extracted.get("stage_task_type") or "").strip(),
				"check_point": check_point,
				"answer_type": answer_type,
				"expected_value": expected_val,
				"min_value": min_val,
				"max_value": max_val,
				"unit": str(extracted.get("unit") or "").strip(),
				"required": _normalize_required(extracted.get("required")),
				"inspection_level": _normalize_level(extracted.get("inspection_level")),
				"verifying_party": _normalize_party(extracted.get("verifying_party")),
				"reference_standard": str(extracted.get("reference_standard") or "").strip(),
				"remarks": str(extracted.get("remarks") or "").strip(),
			}
		)

	if not points:
		frappe.throw(_("No valid inspection points were found in {0}.").format(filename))
	return points, warnings


def _require_qap_manage(plan):
	require_any_access(CAN_DECIDE, CAN_MANAGE_QUALITY, CAN_SETUP)
	if plan.project and frappe.session.user != "Administrator":
		if not user_can_access_project(frappe.session.user, plan.project, plan.company):
			frappe.throw(_("You cannot manage Quality Plans on this project."), frappe.PermissionError)


def _load_plan(plan_name: str, lock: bool = False):
	if lock:
		frappe.db.get_value(QAP_DOCTYPE, plan_name, "name", for_update=True)
	return frappe.get_doc(QAP_DOCTYPE, plan_name)


def _read_attached_file(file_url: str) -> tuple[bytes, str]:
	file_doc_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_doc_name:
		frappe.throw(_("Attached file {0} was not found.").format(file_url))
	file_doc = frappe.get_doc("File", file_doc_name)
	return file_doc.get_content(), file_doc.file_name or file_url


def import_points_from_file(plan_name: str, file_url: str | None = None, replace: bool = True) -> dict:
	"""Import QAP check points from an uploaded .xlsx or .csv file into Anant Quality Plan."""
	plan = _load_plan(plan_name, lock=True)
	plan.check_permission("write")
	if plan.status not in ("Draft", "Revision Requested"):
		frappe.throw(_("Points can only be imported when the Quality Plan is Draft or Revision Requested."))

	target_url = file_url or plan.import_sheet or plan.qap_document
	if not target_url:
		frappe.throw(_("Attach an Excel (.xlsx) or CSV QAP file first."))

	file_bytes, filename = _read_attached_file(target_url)
	parsed_points, warnings = parse_qap_rows(file_bytes, filename)

	# Validate Task Type links gracefully: keep valid Task Types, clear unknown ones with warning
	valid_task_types = set(frappe.get_all("Task Type", pluck="name"))
	for idx, row in enumerate(parsed_points, start=1):
		tt = row.get("stage_task_type")
		if tt and tt not in valid_task_types:
			warnings.append(
				_("Point {0}: Task Type '{1}' does not exist; cleared so it uses the plan's default.").format(
					idx, tt
				)
			)
			row["stage_task_type"] = ""

	if cint(replace):
		plan.set("points", [])
	for row in parsed_points:
		plan.append("points", row)
	if file_url and not plan.import_sheet:
		plan.import_sheet = file_url
	plan.save(ignore_permissions=True)
	return {"imported": len(parsed_points), "warnings": warnings, "total_points": len(plan.points)}


def submit_plan(plan_name: str):
	"""Submit a Draft or Revision Requested QAP for customer / internal QA approval."""
	plan = _load_plan(plan_name, lock=True)
	plan.check_permission("write")
	if plan.status not in ("Draft", "Revision Requested"):
		frappe.throw(_("Only Draft or Revision Requested Quality Plans can be submitted."))
	if not plan.points:
		frappe.throw(_("Add or import at least one inspection point before submitting the QAP."))
	plan.status = "Submitted for Approval"
	plan.submitted_by = frappe.session.user
	plan.submitted_on = now_datetime()
	plan.flags.anant_qap_system = True
	plan.save(ignore_permissions=True)
	return plan


def request_revision(plan_name: str, remarks: str):
	"""Send a submitted QAP back to the author for modification."""
	plan = _load_plan(plan_name, lock=True)
	_require_qap_manage(plan)
	if plan.status != "Submitted for Approval":
		frappe.throw(_("Only submitted Quality Plans can be sent back for modification."))
	if not (remarks or "").strip():
		frappe.throw(_("Enter remarks explaining what needs to be modified."))
	plan.status = "Revision Requested"
	plan.reviewer_remarks = remarks.strip()
	plan.flags.anant_qap_system = True
	plan.save(ignore_permissions=True)
	return plan


def approve_plan(plan_name: str, remarks: str | None = None) -> dict:
	"""Approve a submitted QAP, supersede any older revision, and auto-convert to templates."""
	plan = _load_plan(plan_name, lock=True)
	_require_qap_manage(plan)
	if plan.status != "Submitted for Approval":
		frappe.throw(_("Only submitted Quality Plans can be approved."))
	if not plan.points:
		frappe.throw(_("Cannot approve a Quality Plan with no inspection points."))

	plan.status = "Approved"
	plan.approved_by = frappe.session.user
	plan.approved_on = now_datetime()
	if remarks is not None and remarks.strip():
		plan.reviewer_remarks = remarks.strip()
	plan.flags.anant_qap_system = True
	plan.save(ignore_permissions=True)

	# Mark superseded QAP and disable its generated templates so new tasks use the new revision
	if plan.supersedes and frappe.db.exists(QAP_DOCTYPE, plan.supersedes):
		_supersede_previous_plan(plan.supersedes)

	converted = []
	if cint(plan.auto_convert_on_approve):
		converted = convert_to_templates(plan.name, plan_open_tasks=bool(cint(plan.auto_plan_open_tasks)))
	return {"plan": plan.name, "status": plan.status, "templates": converted}


def _supersede_previous_plan(old_plan_name: str):
	old_plan = _load_plan(old_plan_name, lock=True)
	old_plan.status = "Superseded"
	old_plan.flags.anant_qap_system = True
	old_plan.save(ignore_permissions=True)
	for link in old_plan.generated_templates or []:
		if link.template and frappe.db.exists(templates.TEMPLATE, link.template):
			frappe.db.set_value(templates.TEMPLATE, link.template, "anant_disabled", 1)


def create_revision(plan_name: str):
	"""Clone an Approved or Superseded QAP into a new Draft revision (revision_no + 1)."""
	old = _load_plan(plan_name)
	old.check_permission("read")
	if old.status not in ("Approved", "Superseded"):
		frappe.throw(_("Create a new revision only from an Approved or Superseded Quality Plan."))
	rev = frappe.copy_doc(old)
	rev.status = "Draft"
	rev.revision_no = cint(old.revision_no) + 1
	rev.supersedes = old.name
	rev.submitted_by = None
	rev.submitted_on = None
	rev.approved_by = None
	rev.approved_on = None
	rev.reviewer_remarks = ""
	rev.set("generated_templates", [])
	rev.insert(ignore_permissions=True)
	return rev


def _template_rules_for(plan, stage_task_type: str | None) -> list[dict]:
	rules = []
	if stage_task_type:
		rules.append({"applies_to": "Task Type", "value": stage_task_type})
	if plan.project:
		rules.append({"applies_to": "Project", "value": plan.project})
	elif plan.project_type:
		rules.append({"applies_to": "Project Type", "value": plan.project_type})
	return rules


def _template_name_for(plan, stage_task_type: str | None) -> str:
	base = f"{plan.name}-R{cint(plan.revision_no)}"
	suffix = f" - {stage_task_type}" if stage_task_type else ""
	title = f"{base}{suffix} ({plan.plan_title})"
	return title[:140]


def convert_to_templates(plan_name: str, plan_open_tasks: bool = False) -> list[str]:
	"""Convert an Approved Anant Quality Plan into standard ERPNext Quality Inspection Templates."""
	plan = _load_plan(plan_name, lock=True)
	_require_qap_manage(plan)
	if plan.status != "Approved":
		frappe.throw(_("Only Approved Quality Plans can be converted into inspection templates."))
	if not plan.points:
		frappe.throw(_("Add at least one inspection point before converting to a template."))

	# Group points by Stage / Task Type (falling back to plan.task_type or "")
	grouped: dict[str, list] = {}
	for pt in plan.points:
		stage = (pt.stage_task_type or plan.task_type or "").strip()
		grouped.setdefault(stage, []).append(pt)

	created_names: list[str] = []
	existing_by_stage = {
		(row.stage_task_type or ""): row.template for row in (plan.generated_templates or [])
	}

	for stage, pts in grouped.items():
		tpl_points = [
			{
				"check_point": pt.check_point,
				"answer_type": pt.answer_type or "Reading",
				"expected_value": pt.expected_value,
				"min_value": pt.min_value,
				"max_value": pt.max_value,
				"unit": pt.unit,
				"required": cint(pt.required),
				"inspection_level": pt.inspection_level or "Review",
				"verifying_party": pt.verifying_party or "Own Team",
			}
			for pt in pts
		]
		rules = _template_rules_for(plan, stage or None)
		tpl_name = existing_by_stage.get(stage) or _template_name_for(plan, stage or None)

		if frappe.db.exists(templates.TEMPLATE, tpl_name):
			doc = frappe.get_doc(templates.TEMPLATE, tpl_name)
			doc.anant_inspection_type = "Quality"
			doc.anant_disabled = 0
			doc.anant_quality_plan = plan.name
			doc.anant_description = _("Generated from QAP {0} (Rev {1})").format(
				plan.name, cint(plan.revision_no)
			)
			doc.set(
				"item_quality_inspection_parameter",
				[templates.point_row(p, create=True) for p in tpl_points],
			)
			doc.set("anant_rules", rules)
			doc.save(ignore_permissions=True)
		else:
			doc = templates.make_template(
				name=tpl_name,
				kind="Quality",
				points=tpl_points,
				description=_("Generated from QAP {0} (Rev {1})").format(plan.name, cint(plan.revision_no)),
				enabled=1,
				rules=rules,
				insert=False,
			)
			doc.anant_quality_plan = plan.name
			doc.insert(ignore_permissions=True)

		created_names.append(doc.name)
		if stage not in existing_by_stage:
			plan.append(
				"generated_templates",
				{
					"stage_task_type": stage or None,
					"template": doc.name,
					"points_count": len(pts),
					"created_on": now_datetime(),
				},
			)

	plan.flags.anant_qap_system = True
	plan.save(ignore_permissions=True)

	if plan_open_tasks and plan.project:
		_plan_on_existing_project_tasks(plan, grouped, created_names)

	return created_names


def _plan_on_existing_project_tasks(plan, grouped: dict[str, list], template_names: list[str]):
	"""Optionally plan newly generated templates onto open tasks already in the project."""
	stages = list(grouped.keys())
	stage_to_tpl = dict(zip(stages, template_names, strict=False))
	tasks = frappe.get_all(
		"Task",
		filters={
			"project": plan.project,
			"is_template": 0,
			"anant_stage": ["not in", ["Done", "Cancelled"]],
		},
		fields=["name", "type"],
	)
	for row in tasks:
		tpl = stage_to_tpl.get((row.type or "").strip()) or stage_to_tpl.get("")
		if not tpl:
			continue
		task_doc = frappe.get_doc("Task", row.name)
		created = checks.plan_check(task_doc, tpl, quiet=True)
		if created:
			frappe.db.set_value("Task", task_doc.name, "anant_checks_required", 1, update_modified=False)


def required_witness_parties(template_name: str) -> list[dict]:
	"""Derive unique Hold/Witness party rows required by a QAP-backed template."""
	if not template_name or not frappe.db.exists(templates.TEMPLATE, template_name):
		return []
	tpl = frappe.get_doc(templates.TEMPLATE, template_name)
	# Rank Hold above Witness so if a party has both, Hold wins
	rank = {"Review": 0, "Witness": 1, "Hold": 2}
	by_party: dict[str, str] = {}
	for row in tpl.get("item_quality_inspection_parameter") or []:
		level = row.get("anant_inspection_level") or "Review"
		if level not in ("Witness", "Hold"):
			continue
		party_spec = row.get("anant_verifying_party") or "Own Team"
		for party in PARTY_COMPONENTS.get(party_spec, ("Own Team",)):
			if rank[level] > rank.get(by_party.get(party, "Review"), 0):
				by_party[party] = level
	return [
		{"party_type": party, "inspection_level": level, "required": 1, "status": "Pending"}
		for party, level in by_party.items()
	]
