"""Anant Setup and the Setup Wizard. Every method needs write on Anant Settings (setting Anant up)."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, now_datetime, today

from anant.constants import ACCESS_KEYS, ACCESS_RULES, CAN_SETUP, FEATURES, STAGES
from anant.services import backfill, workflows
from anant.services.access import require_any_access


def _guard():
	require_any_access(CAN_SETUP)


@frappe.whitelist(methods=["GET"])
def state():
	_guard()
	settings = frappe.get_doc("Anant Settings")
	maps = frappe.get_all(
		"Anant Workflow Map", fields=["name", "workflow", "company", "status", "problems", "modified"]
	)
	wfs = workflows.task_workflows()
	for wf in wfs:
		wf.maps = [m for m in maps if m.workflow == wf.name]
		wf.loaded = bool(wf.maps)
		wf.broken = workflows.broken_conditions(frappe.get_cached_doc("Workflow", wf.name))
		# the workflow's own states and the ERPNext roles that act in each, before any map is saved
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
		wf.flaw_count = sum(
			1 for m in wf.maps for line in (m.problems or "").splitlines() if line.startswith(_("Advice: ").strip())
		)
	return {
		"setup_complete": bool(settings.setup_complete),
		"features": {k: {"label": v, "on": bool(settings.get(k))} for k, v in FEATURES.items()},
		"access": access_rows(),
		"stages": STAGES,
		"roles": frappe.get_all(
			"Role",
			filters={
				"desk_access": 1,
				"disabled": 0,
				"name": ["not in", ["Administrator", "Guest", "All", "Desk User"]],
			},
			pluck="name",
			order_by="name asc",
		),
		"role_profiles": frappe.get_all("Role Profile", filters={"name": ["like", "Anant %"]}, pluck="name"),
		"companies": frappe.get_all("Company", fields=["name", "abbr"], order_by="name asc"),
		"company_settings": frappe.get_all("Anant Company Settings", fields=["company", "enabled"]),
		"workflows": wfs,
		"active_workflow": workflows.active_workflow(),
		"needs_review": [m for m in maps if m.status == "Needs review"],
		"templates": _templates(),
		"demo_project": settings.demo_project,
		"existing_tasks": backfill.pending_counts(),
		"erpnext_ready": {
			"company": bool(frappe.db.count("Company")),
			"projects": "Projects"
			in (frappe.get_all("Module Def", filters={"app_name": "erpnext"}, pluck="name")),
		},
	}


@frappe.whitelist(methods=["POST"])
def bring_in_tasks():
	"""Give existing ERPNext tasks a stage and a team (from Assigned To), in the background."""
	_guard()
	backfill.enqueue(force=True)
	return backfill.pending_counts()


def _templates():
	from anant.services import templates

	rows = templates.templates(enabled_only=False)
	for r in rows:
		r.enabled = 0 if r.anant_disabled else 1

	def counts(child):
		return dict(
			frappe.get_all(
				child,
				filters={"parenttype": templates.TEMPLATE, "parent": ["in", [r.name for r in rows] or [""]]},
				fields=["parent", {"COUNT": "*", "as": "n"}],
				group_by="parent",
				as_list=True,
			)
		)

	points, rules = counts("Item Quality Inspection Parameter"), counts("Anant Inspection Template Rule")
	for r in rows:
		r.points, r.rules = points.get(r.name, 0), rules.get(r.name, 0)
	return rows


@frappe.whitelist(methods=["POST"])
def set_template_enabled(name: str, enabled: int):
	"""Switch an inspection template on or off from Anant Setup."""
	_guard()
	from anant.services import templates

	frappe.db.set_value(templates.TEMPLATE, name, "anant_disabled", 0 if cint(enabled) else 1)
	return _templates()


@frappe.whitelist(methods=["POST"])
def make_working_copy(workflow: str):
	"""Copy a Task workflow without the steps that cannot run on this site."""
	_guard()
	return workflows.working_copy(workflow)


@frappe.whitelist(methods=["POST"])
def copy_workflow(workflow: str, name: str):
	"""A customer's own copy of a workflow (for example a ready-made template) to change in
	ERPNext. The copy is inactive and keeps the meanings set on the original."""
	_guard()
	if not (name or "").strip():
		frappe.throw(_("Give the new workflow a name."))
	return workflows.working_copy(workflow, name=name)


@frappe.whitelist(methods=["GET"])
def workflow_preview(workflow: str, company: str | None = None):
	_guard()
	wf = frappe.get_doc("Workflow", workflow)
	if wf.document_type != "Task":
		frappe.throw(_("Pick a workflow for Tasks."))
	name = frappe.db.get_value(
		"Anant Workflow Map", {"workflow": workflow, "company": company or ["is", "not set"]}, "name"
	)
	# what each state means: the saved map, then the meanings set on the workflow in ERPNext, then
	# a suggestion from the state's name (only for states nobody has set up yet)
	set_on_workflow = (
		{r["workflow_state"]: r for r in workflows.workflow_rows(workflow)} if workflows.has_meanings(wf) else {}
	)
	suggested = workflows.suggested_rows(workflow)
	if name:
		existing = frappe.get_doc("Anant Workflow Map", name)
		known = {r.workflow_state: r.as_dict() for r in existing.states}
		status = existing.status
		changes_actions = existing.get("changes_actions") or ""
		flaw_check_enabled = cint(existing.flaw_check_enabled)
		grant_decide = cint(existing.grant_decide_duty_on_final)
	else:
		known = {}
		status = None
		changes_actions = ""
		flaw_check_enabled, grant_decide = 1, 0
	rows = [
		known.get(s.state) or set_on_workflow.get(s.state) or r
		for s, r in zip(wf.states, suggested, strict=False)
	]
	clean = [{k: r.get(k) for k in workflows.MAP_ROW_FIELDS} for r in workflows.normalise_rows(workflow, rows)]
	from anant.services import levels

	clean = levels.detect(workflow, clean)
	styles = dict(
		frappe.get_all("Workflow State", filters={"name": ["in", [r["workflow_state"] for r in clean] or [""]]},
			fields=["name", "style"], as_list=True)
	)
	cancelled = {r["workflow_state"] for r in clean if cint(r.get("is_cancelled"))}
	for r in clean:
		r["color"] = workflows.state_color(styles.get(r["workflow_state"]), frappe._dict(r))
		r["roles"] = sorted({t.allowed for t in wf.transitions if t.state == r["workflow_state"] and t.next_state not in cancelled})
	probe = frappe.new_doc("Anant Workflow Map")
	probe.workflow = workflow
	for r in clean:
		probe.append("states", r)
	return {
		"levels": levels.describe(probe),
		"workflow": workflow,
		"is_active": wf.is_active,
		"status": status,
		"rows": clean,
		"transitions": [
			{
				"state": t.state,
				"action": t.action,
				"next_state": t.next_state,
				"allowed": t.allowed,
				"reason": t.get("anant_reason") or "",
			}
			for t in wf.transitions
		],
		"meanings_on_workflow": bool(set_on_workflow),
		"problems": workflows.check_map_fatal(probe),
		"warnings": workflows.check_map_flaws(probe) if flaw_check_enabled else [],
		"changes_actions": changes_actions,
		"flaw_check_enabled": flaw_check_enabled,
		"grant_decide_duty_on_final": grant_decide,
		"company": company or None,
		"companies": frappe.get_all("Company", pluck="name", order_by="name asc"),
	}


@frappe.whitelist(methods=["POST"])
def save_workflow_map(
	workflow: str,
	rows: str | list,
	company: str | None = None,
	activate: int = 0,
	changes_actions: str | None = None,
	flaw_check_enabled: int | None = None,
	grant_decide_duty_on_final: int | None = None,
):
	_guard()
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	wf_map, problems = workflows.save_map(
		workflow,
		rows,
		company or None,
		activate=bool(cint(activate)),
		changes_actions=changes_actions,
		flaw_check_enabled=flaw_check_enabled,
		grant_decide_duty_on_final=grant_decide_duty_on_final,
	)
	return {
		"name": wf_map.name,
		"status": wf_map.status,
		"problems": problems,
		"warnings": wf_map.flags.get("flaws") or [],
		"access_proposed": wf_map.flags.access_proposed or [],
	}


@frappe.whitelist(methods=["POST"])
def give_access(rows: str | list):
	"""Give the permissions Anant proposed after a workflow map was saved, once the administrator agrees."""
	_guard()
	from anant.services import levels

	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	return levels.give_access(rows)


@frappe.whitelist(methods=["GET", "POST"])
def check_workflow_flaws(workflow: str, company: str | None = None, rows: str | list | None = None):
	"""The problems that stop a workflow from being used and the advice about it, on demand, for
	a workflow that is loaded or not yet loaded (or for the rows being edited, when given)."""
	_guard()
	if rows:
		from anant.services import levels

		rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
		wf_map = frappe.new_doc("Anant Workflow Map")
		wf_map.workflow = workflow
		for r in levels.detect(workflow, workflows.normalise_rows(workflow, rows)):
			wf_map.append("states", {k: r.get(k) for k in workflows.MAP_ROW_FIELDS})
	else:
		wf_map = workflows._map_for_switch(workflow, company or None)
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


def access_rows() -> list[dict]:
	"""Each Anant permission with the roles that have it, read from the site's own role permissions."""
	from anant.services.access import access_roles, label

	held = access_roles()
	return [
		{
			"access": key,
			"label": label(key),
			"doctype": ACCESS_RULES[key][0],
			"ptype": ACCESS_RULES[key][1],
			"roles": sorted(held.get(key, set())),
		}
		for key in ACCESS_KEYS
	]


@frappe.whitelist(methods=["POST"])
def save_access(rows: str | list):
	"""Set which roles have each Anant permission, from rows {access, roles: [...]} (or one row
	{access, role} per role). Writes the same Custom DocPerm rows Role Permission Manager does:
	roles added get the permission, roles left out lose it. Permissions not in the rows are left
	as they are."""
	_guard()
	from anant.install import setup_project_access
	from anant.services.access import access_roles, check_role_may_have_access, grant, revoke

	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	wanted: dict[str, set[str]] = {}
	for row in rows or []:
		key = row.get("access")
		if key not in ACCESS_KEYS:
			continue
		roles = row.get("roles") if row.get("roles") is not None else [row.get("role")]
		wanted.setdefault(key, set())
		for role in filter(None, roles):
			check_role_may_have_access(role)
			wanted[key].add(role)
	held = access_roles()
	for key in ACCESS_KEYS:
		if key not in wanted:
			continue
		for role in wanted[key] - held.get(key, set()):
			grant(key, role)
		for role in held.get(key, set()) - wanted[key]:
			if key == CAN_SETUP and role == "System Manager":
				continue  # never lock every administrator out of Anant Setup
			revoke(key, role)
	setup_project_access()
	return access_rows()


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


@frappe.whitelist(methods=["GET"])
def people():
	_guard()
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		fields=["name", "full_name", "role_profile_name", "user_image"],
		order_by="full_name asc",
		limit=1000,
	)
	limited = set(
		frappe.get_all("User Permission", filters={"allow": "Company"}, pluck="user", distinct=True)
	)
	for user in users:
		# a first Company limit narrows what the person sees across all of ERPNext
		user.company_limited = user.name in limited
	return users


def _apply_people(rows, companies, limit_new_users: bool = False) -> list[str]:
	"""Give each picked person their role profile's roles and the chosen companies. A person with
	no Company limit yet sees every company today; their first limit would hide the other
	companies from them everywhere in ERPNext, so they are only limited when the administrator
	ticked that. Returns the people left unlimited."""
	left_open = []
	for row in rows or []:
		user = row.get("user")
		profile = row.get("role_profile")
		if not user or not frappe.db.exists("User", user):
			continue
		doc = frappe.get_doc("User", user)
		if profile:
			# add the profile's roles without removing roles the person already has
			roles = frappe.get_all(
				"Has Role", filters={"parenttype": "Role Profile", "parent": profile}, pluck="role"
			)
			if "System Manager" not in frappe.get_roles():
				# an Anant administrator may hand out Anant's own roles, nothing broader
				from anant.constants import ANANT_ROLES

				roles = [r for r in roles if r in ANANT_ROLES]
			doc.flags.ignore_permissions = True
			doc.add_roles(*roles)
		if not limit_new_users and not frappe.db.exists("User Permission", {"user": user, "allow": "Company"}):
			left_open.append(user)
			continue
		for company in row.get("companies") or companies or []:
			if not frappe.db.exists(
				"User Permission", {"user": user, "allow": "Company", "for_value": company}
			):
				frappe.get_doc(
					{
						"doctype": "User Permission",
						"user": user,
						"allow": "Company",
						"for_value": company,
						"apply_to_all_doctypes": 1,
					}
				).insert(ignore_permissions=True)
	return left_open


@frappe.whitelist(methods=["POST"])
def apply_wizard(payload: str | dict):
	"""Apply every wizard choice in one go. Nothing on the site changes before this call."""
	_guard()
	data = frappe.parse_json(payload) if isinstance(payload, str) else payload
	companies = data.get("companies") or []
	if companies:
		save_companies(companies)
	if data.get("features") is not None:
		save_features(data["features"])
	if data.get("access"):
		save_access(data["access"])
	wf = data.get("workflow") or {}
	result = {}
	if wf.get("name") and wf.get("rows"):
		_map, problems = workflows.save_map(
			wf["name"],
			wf["rows"],
			None,
			activate=bool(wf.get("activate")),
			changes_actions=wf.get("changes_actions"),
			flaw_check_enabled=wf.get("flaw_check_enabled"),
			grant_decide_duty_on_final=wf.get("grant_decide_duty_on_final"),
		)
		result["workflow_problems"] = problems
		result["workflow_flaws"] = _map.flags.get("flaws") or []
		result["access_proposed"] = _map.flags.get("access_proposed") or []
	result["not_limited"] = _apply_people(data.get("people"), companies, bool(cint(data.get("limit_new_users"))))
	if data.get("load_sample_checks"):
		load_sample_templates()
	if data.get("sample_data"):
		create_demo(companies[0] if companies else None)
	settings = frappe.get_doc("Anant Settings")
	settings.setup_complete = 1
	settings.setup_completed_on = now_datetime()
	settings.save(ignore_permissions=True)
	from anant.services import activity

	activity.log(None, "Setup", _("Setup Wizard finished by {0}").format(frappe.session.user))
	backfill.enqueue()
	result["home"] = "anant-setup"
	return result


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
