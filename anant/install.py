"""Install, migrate and uninstall.

Everything Anant needs is created here or shipped as doctype files and fixtures, so a site needs no
manual setup after `bench --site <site> install-app anant`. Every step is idempotent: after_migrate
runs the same steps, so `bench migrate` repairs anything missing.
"""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from anant.constants import (
	ANANT_ROLES,
	DEFAULT_DUTY_ROLES,
	FEATURES,
	PAGE_DUTIES,
	ROLE_QUALITY,
	ROLE_SAFETY,
)

SUPPORTED_MAJOR = 16

TASK_FIELDS = [
	{
		"fieldname": "anant_stage",
		"label": "Stage",
		"fieldtype": "Select",
		"options": "\nNot started\nIn progress\nIn review\nChanges needed\nDone\nCancelled",
		"insert_after": "status",
		"read_only": 1,
		"in_list_view": 1,
		"in_standard_filter": 1,
		"no_copy": 1,
		"description": "Set by Anant from the workflow state.",
	},
	{
		"fieldname": "anant_team_tab",
		"label": "Task team",
		"fieldtype": "Tab Break",
		"insert_after": "template_task",
	},
	{
		"fieldname": "anant_team",
		"label": "Task team",
		"fieldtype": "Table",
		"options": "Anant Task Member",
		"insert_after": "anant_team_tab",
		"no_copy": 1,
		"description": "One owner, any number of helpers. Shares of work add up to 100%.",
	},
	{
		"fieldname": "anant_team_cb",
		"fieldtype": "Section Break",
		"insert_after": "anant_team",
	},
	{
		"fieldname": "anant_task_size",
		"label": "Task size",
		"fieldtype": "Select",
		"options": "Small\nStandard\nLarge",
		"insert_after": "anant_team_cb",
	},
	{
		"fieldname": "anant_checks_required",
		"label": "Checks must pass before this task is done",
		"fieldtype": "Check",
		"insert_after": "anant_task_size",
		"no_copy": 1,
	},
	{
		"fieldname": "anant_reviews_tab",
		"label": "Reviews and checks",
		"fieldtype": "Tab Break",
		"insert_after": "anant_checks_required",
	},
	{
		"fieldname": "anant_review_round",
		"label": "Review round",
		"fieldtype": "Int",
		"insert_after": "anant_reviews_tab",
		"read_only": 1,
		"no_copy": 1,
	},
	{
		"fieldname": "anant_panel",
		"fieldtype": "HTML",
		"insert_after": "anant_review_round",
	},
]

QUALITY_ACTION_FIELDS = [
	{
		"fieldname": "anant_section",
		"label": "Raised from",
		"fieldtype": "Section Break",
		"insert_after": "feedback",
		"collapsible": 0,
		"depends_on": "anant_task",
	},
	{
		"fieldname": "anant_task",
		"label": "Task",
		"fieldtype": "Link",
		"options": "Task",
		"insert_after": "anant_section",
		"read_only": 1,
		"search_index": 1,
	},
	{
		"fieldname": "anant_check_doctype",
		"label": "Check type",
		"fieldtype": "Link",
		"options": "DocType",
		"insert_after": "anant_task",
		"read_only": 1,
		"link_filters": '[["DocType","name","in",["Anant Quality Check","Anant Safety Check"]]]',
	},
	{
		"fieldname": "anant_check",
		"label": "Check",
		"fieldtype": "Dynamic Link",
		"options": "anant_check_doctype",
		"insert_after": "anant_check_doctype",
		"read_only": 1,
	},
]

CUSTOM_FIELDS = {"Task": TASK_FIELDS, "Quality Action": QUALITY_ACTION_FIELDS}

# Roles that may create and edit Quality Actions, shipped as Custom DocPerm rows.
QUALITY_ACTION_ROLES = (ROLE_QUALITY, ROLE_SAFETY)

WORKFLOW_STATES = {
	"To Do": "",
	"Working": "Primary",
	"Submitted for Review": "Info",
	"Checks Pending": "Warning",
	"Changes Needed": "Warning",
	"Completed": "Success",
	"Cancelled": "Inverse",
}
WORKFLOW_ACTIONS = [
	"Start",
	"Submit for Review",
	"Approve",
	"Send Back",
	"Resubmit",
	"Send for Checks",
	"Mark Complete",
	"Cancel Task",
]


def before_install():
	check_versions()


def check_versions():
	major = int(frappe.__version__.split(".")[0])
	if major != SUPPORTED_MAJOR:
		frappe.throw(
			_("Anant needs Frappe version {0}. This site has {1}.").format(
				SUPPORTED_MAJOR, frappe.__version__
			)
		)
	if "erpnext" not in frappe.get_installed_apps():
		frappe.throw(_("Install ERPNext before Anant."))


def after_install():
	setup()
	_bring_in_tasks()


def after_migrate():
	setup()
	_bring_in_tasks()


def _bring_in_tasks():
	from anant.services import backfill

	try:
		backfill.enqueue(force=True)  # also repairs task shares; only changes what is missing
	except Exception:
		# no background workers (e.g. during a fresh install): Anant Setup has a button for it
		frappe.log_error(title="Anant: could not queue bringing in existing tasks")


def setup():
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	setup_settings()
	setup_quality_action_permissions()
	setup_project_access()
	setup_workflow_templates()
	sync_page_roles()
	frappe.db.commit()
	adopt_workflow()


def adopt_workflow():
	"""Use the site's Task workflow straight away (see workflows.adopt_workflow)."""
	from anant.services import workflows

	try:
		workflows.adopt_workflow()
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Anant could not set up the task workflow on its own")


def setup_settings():
	settings = frappe.get_doc("Anant Settings")
	if settings.duties:
		return
	for f in FEATURES:
		settings.set(f, 1)
	for duty, roles in DEFAULT_DUTY_ROLES.items():
		for role in roles:
			if frappe.db.exists("Role", role):
				settings.append("duties", {"duty": duty, "role": role})
	settings.flags.ignore_permissions = True
	settings.save()


def setup_quality_action_permissions():
	from frappe.permissions import add_permission, update_permission_property

	for role in QUALITY_ACTION_ROLES:
		if not frappe.db.exists("Role", role):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": "Quality Action", "role": role, "permlevel": 0}):
			continue
		add_permission("Quality Action", role, 0)
		for ptype in ("read", "write", "create", "report", "print"):
			update_permission_property("Quality Action", role, 0, ptype, 1, validate=False)


def setup_project_access():
	"""ERPNext checks Project "select" permission whenever a task's status changes. Every role that
	holds an Anant duty gets select and read on Project (limited by User Permissions as usual), so
	team members can move their own tasks. Shipped as Custom DocPerm rows, visible in Role Permission
	Manager. Runs again whenever the Duties table changes, so custom roles are covered too."""
	from frappe.permissions import add_permission, update_permission_property

	from anant.services.duties import get_duty_roles

	roles = set(ANANT_ROLES)
	for duty_roles in get_duty_roles().values():
		roles |= duty_roles
	roles.discard("System Manager")
	for role in sorted(roles):
		if not frappe.db.exists("Role", role):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": "Project", "role": role, "permlevel": 0}):
			continue
		add_permission("Project", role, 0)
		for ptype in ("select", "read"):
			update_permission_property("Project", role, 0, ptype, 1, validate=False)


def setup_workflow_templates():
	"""Three ready-made Task workflows, created inactive so the site's own workflow is untouched."""
	for state, style in WORKFLOW_STATES.items():
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc(
				{"doctype": "Workflow State", "workflow_state_name": state, "style": style}
			).insert(ignore_permissions=True)
	for action in WORKFLOW_ACTIONS:
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)
	for name, spec in workflow_templates().items():
		if frappe.db.exists("Workflow", name):
			# a reinstall finds the templates already there; make sure their state column is too
			frappe.get_doc("Workflow", name).create_custom_field_for_workflow_state()
			continue
		wf = frappe.get_doc(
			{
				"doctype": "Workflow",
				"workflow_name": name,
				"document_type": "Task",
				"is_active": 0,
				"override_status": 0,
				"send_email_alert": 0,
				"workflow_state_field": "workflow_state",
			}
		)
		for state, status in spec["states"]:
			wf.append(
				"states",
				{
					"state": state,
					"doc_status": "0",
					"allow_edit": "Desk User",
					"update_field": "status",
					"update_value": status,
				},
			)
		for state, action, next_state, role in spec["transitions"]:
			wf.append(
				"transitions",
				{
					"state": state,
					"action": action,
					"next_state": next_state,
					"allowed": role,
					"allow_self_approval": 1,
				},
			)
		wf.flags.ignore_permissions = True
		wf.insert()


def workflow_templates() -> dict:
	tm, pm = "Anant Team Member", "Anant Project Manager"
	states_simple = [
		("To Do", "Open"),
		("Working", "Working"),
		("Completed", "Completed"),
		("Cancelled", "Cancelled"),
	]
	t_simple = [
		("To Do", "Start", "Working", tm),
		("Working", "Mark Complete", "Completed", tm),
		("To Do", "Cancel Task", "Cancelled", pm),
		("Working", "Cancel Task", "Cancelled", pm),
	]
	states_review = [
		("To Do", "Open"),
		("Working", "Working"),
		("Submitted for Review", "Pending Review"),
		("Changes Needed", "Working"),
		("Completed", "Completed"),
		("Cancelled", "Cancelled"),
	]
	t_review = [
		("To Do", "Start", "Working", tm),
		("Working", "Submit for Review", "Submitted for Review", tm),
		("Submitted for Review", "Approve", "Completed", pm),
		("Submitted for Review", "Send Back", "Changes Needed", pm),
		("Changes Needed", "Resubmit", "Submitted for Review", tm),
		("To Do", "Cancel Task", "Cancelled", pm),
		("Working", "Cancel Task", "Cancelled", pm),
	]
	states_checks = states_review[:3] + [("Checks Pending", "Pending Review")] + states_review[3:]
	t_checks = [
		("To Do", "Start", "Working", tm),
		("Working", "Submit for Review", "Submitted for Review", tm),
		("Submitted for Review", "Send for Checks", "Checks Pending", pm),
		("Submitted for Review", "Send Back", "Changes Needed", pm),
		("Checks Pending", "Mark Complete", "Completed", pm),
		("Checks Pending", "Send Back", "Changes Needed", pm),
		("Changes Needed", "Resubmit", "Submitted for Review", tm),
		("To Do", "Cancel Task", "Cancelled", pm),
		("Working", "Cancel Task", "Cancelled", pm),
	]
	return {
		"Anant Simple": {"states": states_simple, "transitions": t_simple},
		"Anant With Review": {"states": states_review, "transitions": t_review},
		"Anant With Review and Checks": {"states": states_checks, "transitions": t_checks},
	}


def sync_page_roles():
	"""Give each Anant page the roles that hold its duties, so custom roles see the right screens."""
	from anant.services.duties import clear_cache, get_duty_roles

	clear_cache()
	duty_roles = get_duty_roles()
	for page, duties in PAGE_DUTIES.items():
		if not frappe.db.exists("Page", page):
			continue
		wanted = set()
		for duty in duties:
			wanted |= duty_roles.get(duty, set())
		wanted.add("System Manager")
		existing = set(
			frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": page}, pluck="role")
		)
		if existing == wanted:
			continue
		doc = frappe.get_doc("Page", page)
		doc.set("roles", [{"role": r} for r in sorted(wanted) if frappe.db.exists("Role", r)])
		doc.flags.ignore_permissions = True
		# Page.on_update exports to files in developer mode; write the child rows only.
		frappe.db.delete("Has Role", {"parenttype": "Page", "parent": page})
		for idx, row in enumerate(doc.roles, 1):
			row.idx = idx
			row.parent, row.parenttype, row.parentfield = page, "Page", "roles"
			row.db_insert()
	frappe.clear_cache()


def before_uninstall():
	"""Remove what Anant added to ERPNext's own doctypes. Anant's own records go with its doctypes."""
	for doctype, fields in CUSTOM_FIELDS.items():
		for f in fields:
			name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": f["fieldname"]})
			if name:
				frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	frappe.db.delete("Custom DocPerm", {"parent": "Quality Action", "role": ["in", list(ANANT_ROLES)]})
	frappe.db.delete("Custom DocPerm", {"parent": "Project", "role": ["in", list(ANANT_ROLES)]})
	for name in frappe.get_all("Anant Workflow Map", pluck="name"):
		frappe.delete_doc("Anant Workflow Map", name, ignore_permissions=True, force=True)
	frappe.clear_cache(doctype="Task")
	frappe.clear_cache(doctype="Quality Action")
