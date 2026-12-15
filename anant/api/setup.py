"""Anant Setup: what only Anant knows. Workflows are built in the Workflow builder, permissions
in Role Permission Manager, templates in Quality Inspection Template. Every method needs write on
Anant Settings (setting Anant up)."""

import frappe
from frappe.utils import add_days, cint, today

from anant.constants import CAN_SETUP, FEATURES, STAGES
from anant.services import backfill, workflows
from anant.services.access import require_any_access


def _guard():
	require_any_access(CAN_SETUP)


@frappe.whitelist(methods=["GET"])
def state():
	_guard()
	settings = frappe.get_doc("Anant Settings")
	wfs = workflows.task_workflows()
	needs_review = []
	for wf in wfs:
		doc = frappe.get_cached_doc("Workflow", wf.name)
		wf.loaded = workflows.has_meanings(doc)
		wf.broken = workflows.broken_conditions(doc)
		# the workflow's own states, the roles that act in each and what each means to Anant
		wf.states = [
			{
				k: m[k]
				for k in (
					"name",
					"color",
					"roles",
					"open_review",
					"final_level",
					"is_closed",
					"is_cancelled",
					"is_rework",
					"checks_must_pass",
					"meaning",
					"flow_index",
					"reachable",
					"leads_to",
				)
			}
			for m in workflows.states_meta(None, wf.name)
		]
		wf.unset = sum(1 for m in wf.states if not m["meaning"]) if wf.loaded else 0
		wf_map = workflows.build_map(wf.name) if wf.loaded else None
		wf.flaw_count = (
			len(workflows.check_map_flaws(wf_map)) if wf_map and cint(wf_map.flaw_check_enabled) and wf.is_active else 0
		)
		if wf.is_active and (wf.unset or wf.broken):
			needs_review.append(wf.name)
	return {
		"features": {k: {"label": v, "on": bool(settings.get(k))} for k, v in FEATURES.items()},
		"stages": STAGES,
		"companies": frappe.get_all("Company", fields=["name", "abbr"], order_by="name asc"),
		"company_settings": frappe.get_all("Anant Company Settings", fields=["company", "enabled"]),
		"workflows": wfs,
		"active_workflow": workflows.active_workflow(),
		"needs_review": needs_review,
		"demo_project": settings.demo_project,
		"existing_tasks": backfill.pending_counts(),
	}


@frappe.whitelist(methods=["POST"])
def bring_in_tasks():
	"""Give existing tasks a stage and a team (from Assigned To), in the background."""
	_guard()
	backfill.enqueue(force=True)
	return backfill.pending_counts()


@frappe.whitelist(methods=["POST"])
def make_working_copy(workflow: str):
	"""Copy a Task workflow without the steps that cannot run on this site."""
	_guard()
	return workflows.working_copy(workflow)


@frappe.whitelist(methods=["GET", "POST"])
def check_workflow_flaws(workflow: str):
	"""The problems that stop a workflow from being used and the advice about it, read from the
	meanings set on it in the Workflow builder (or the suggested ones when it has none)."""
	_guard()
	wf_map = workflows._map_for_switch(workflow)
	return {"workflow": workflow, "fatal": workflows.check_map_fatal(wf_map), "flaws": workflows.check_map_flaws(wf_map)}


@frappe.whitelist(methods=["GET"])
def switch_preview(workflow: str):
	"""What enabling a workflow would do to open tasks, with its problems and advice."""
	_guard()
	return workflows.switch_preview(workflow)


@frappe.whitelist(methods=["POST"])
def enable_workflow(workflow: str, state_mapping: str | dict | None = None, skip_flaw_check: int = 0):
	"""Switch to a workflow, moving open tasks from states it does not have as asked."""
	_guard()
	mapping = frappe.parse_json(state_mapping) if isinstance(state_mapping, str) and state_mapping else (state_mapping or {})
	return workflows.enable_workflow(workflow, mapping or None, skip_flaw_check=bool(cint(skip_flaw_check)))


@frappe.whitelist(methods=["POST"])
def save_features(features: str | dict):
	_guard()
	features = frappe.parse_json(features) if isinstance(features, str) else features
	settings = frappe.get_doc("Anant Settings")
	for key in FEATURES:
		if key in features:
			settings.set(key, 1 if features[key] else 0)
	settings.save(ignore_permissions=True)
	return {k: bool(settings.get(k)) for k in FEATURES}


@frappe.whitelist(methods=["POST"])
def save_companies(companies: str | list):
	_guard()
	companies = frappe.parse_json(companies) if isinstance(companies, str) else companies
	for name in frappe.get_all("Company", pluck="name"):
		on = name in companies
		if frappe.db.exists("Anant Company Settings", name):
			frappe.db.set_value("Anant Company Settings", name, "enabled", 1 if on else 0)
		elif on:
			frappe.get_doc({"doctype": "Anant Company Settings", "company": name, "enabled": 1}).insert(ignore_permissions=True)
	return companies


SAMPLE_TEMPLATES = [
	{
		"template_name": "Electrical panel installation",
		"check_type": "Quality",
		"description": "Sample quality inspection for distribution board installation.",
		"items": [
			{
				"check_point": "Panel fixed level and plumb",
				"answer_type": "Yes or no",
				"expected_value": "Yes",
			},
			{
				"check_point": "Cable glands as per schedule",
				"answer_type": "Yes or no",
				"expected_value": "Yes",
			},
			{"check_point": "Earth continuity", "answer_type": "Reading", "max_value": 1, "unit": "ohm"},
			{
				"check_point": "Insulation resistance",
				"answer_type": "Reading",
				"min_value": 1,
				"unit": "megohm",
			},
			{"check_point": "Torque marks on terminals", "answer_type": "Yes or no", "expected_value": "Yes"},
		],
	},
	{
		"template_name": "Concrete pour readiness",
		"check_type": "Quality",
		"description": "Sample quality inspection before a concrete pour.",
		"items": [
			{"check_point": "Cover blocks in place", "answer_type": "Yes or no", "expected_value": "Yes"},
			{
				"check_point": "Slump",
				"answer_type": "Reading",
				"min_value": 75,
				"max_value": 125,
				"unit": "mm",
			},
			{
				"check_point": "Formwork cleaned and oiled",
				"answer_type": "Yes or no",
				"expected_value": "Yes",
			},
		],
	},
	{
		"template_name": "Work at height",
		"check_type": "Safety",
		"description": "Sample safety inspection for work above 2 m.",
		"items": [
			{"check_point": "Harness worn and anchored", "answer_type": "Safe or not safe"},
			{"check_point": "Scaffold tagged and inspected", "answer_type": "Safe or not safe"},
			{"check_point": "Edge protection in place", "answer_type": "Safe or not safe"},
			{"check_point": "Area below barricaded", "answer_type": "Safe or not safe", "required": 0},
		],
	},
	{
		"template_name": "Live work isolation",
		"check_type": "Safety",
		"description": "Sample safety inspection before electrical work.",
		"items": [
			{"check_point": "Supply isolated and locked out", "answer_type": "Safe or not safe"},
			{"check_point": "Tested dead at point of work", "answer_type": "Safe or not safe"},
			{"check_point": "Permit to work issued", "answer_type": "Safe or not safe"},
		],
	},
]




@frappe.whitelist(methods=["POST"])
def load_sample_templates():
	_guard()
	made = []
	from anant.services import templates

	for spec in SAMPLE_TEMPLATES:
		if frappe.db.exists(templates.TEMPLATE, spec["template_name"]):
			continue
		doc = templates.make_template(spec["template_name"], spec["check_type"], spec["items"], spec["description"])
		made.append(doc.name)
	return made


@frappe.whitelist(methods=["POST"])
def create_demo(company: str | None = None):
	"""One sample project with a task in each stage. Removed again with delete_demo."""
	_guard()
	settings = frappe.get_doc("Anant Settings")
	if settings.demo_project and frappe.db.exists("Project", settings.demo_project):
		return settings.demo_project
	company = (
		company or frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
	)
	project = frappe.get_doc(
		{
			"doctype": "Project",
			"project_name": "Anant sample project",
			"company": company,
			"status": "Open",
			"expected_start_date": today(),
			"expected_end_date": add_days(today(), 30),
		}
	).insert(ignore_permissions=True)
	me = frappe.session.user
	for idx, subject in enumerate(
		[
			"Site survey",
			"Install DB panels",
			"Lighting layout markup",
			"Earthing pit test",
			"Handover documents",
		]
	):
		frappe.get_doc(
			{
				"doctype": "Task",
				"subject": f"{subject} (sample)",
				"project": project.name,
				"company": company,
				"exp_start_date": add_days(today(), idx - 3),
				"exp_end_date": add_days(today(), idx * 2 - 2),
				"anant_team": [{"user": me, "member_role": "Owner", "share": 100}],
			}
		).insert(ignore_permissions=True)
	settings.demo_project = project.name
	settings.save(ignore_permissions=True)
	return project.name


@frappe.whitelist(methods=["POST"])
def delete_demo():
	_guard()
	settings = frappe.get_doc("Anant Settings")
	project = settings.demo_project
	if not project or not frappe.db.exists("Project", project):
		settings.demo_project = None
		settings.save(ignore_permissions=True)
		return None
	for task in frappe.get_all("Task", filters={"project": project}, pluck="name", order_by="lft desc"):
		for doctype in (
			"Anant Review Round",
			"Anant Quality Inspection",
			"Anant Safety Inspection",
			"Anant Deadline Extension",
			"Anant Handover",
			"Anant Collaboration Request",
		):
			for name in frappe.get_all(doctype, filters={"task": task}, pluck="name"):
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		frappe.delete_doc("Task", task, ignore_permissions=True, force=True)
	frappe.delete_doc("Project", project, ignore_permissions=True, force=True)
	settings.demo_project = None
	settings.save(ignore_permissions=True)
	return project
