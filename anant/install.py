"""Install, migrate and uninstall.

Everything Anant needs is created here or shipped as doctype files (Anant ships no fixtures), so a
site needs no manual setup after `bench --site <site> install-app anant`. Every step is idempotent: after_migrate
runs the same steps, so `bench migrate` repairs anything missing.
"""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from anant.constants import (
	ANANT_ROLES,
	CAN_ASSIGN,
	ERP_QUALITY_MGR,
	ERP_SAFETY_MGR,
	FEATURES,
	ROLE_ADMIN,
	ROLE_MEMBER,
	ROLE_PM,
	ROLE_QUALITY,
	ROLE_QUALITY_MGR,
	ROLE_REVIEWER,
	ROLE_SAFETY,
	ROLE_SAFETY_MGR,
	ROLE_VIEWER,
)

SUPPORTED_MAJOR = 16

# Desk condition: the signed-in person picks Task Owners (boot info carries their Anant permissions)
_CAN_ASSIGN = f"((frappe.boot.anant || {{}}).access || []).includes('{CAN_ASSIGN}')"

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
		"search_index": 1,
		"description": "Derived by Anant from the workflow state.",
	},
	{
		# only while a task is being made: it lets the quick-entry pop-up name the owner, and on save
		# it becomes the Owner row of the Users tab and is cleared (the Users tab is the record)
		"fieldname": "anant_task_owner",
		"label": "Task Owner",
		"fieldtype": "Link",
		"options": "User",
		"insert_after": "subject",
		"allow_in_quick_entry": 1,
		# shown to people who pick owners ("Assign task users"); anyone else owns what they make
		"depends_on": f"eval:doc.__islocal && !doc.is_template && {_CAN_ASSIGN}",
		"mandatory_depends_on": f"eval:doc.__islocal && !doc.is_template && !(doc.anant_team || []).length && {_CAN_ASSIGN}",
		"no_copy": 1,
		"description": "User responsible for this task. After saving, the Users tab lists the Task Owner and contributors.",
	},
	{
		"fieldname": "anant_team_tab",
		"label": "Users",
		"fieldtype": "Tab Break",
		"insert_after": "template_task",
	},
	{
		"fieldname": "anant_team",
		"label": "Users",
		"fieldtype": "Table",
		"options": "Anant Task Member",
		"insert_after": "anant_team_tab",
		"no_copy": 1,
		"description": "One Task Owner and any number of contributors. Work shares must total 100%.",
	},
	{
		"fieldname": "anant_team_cb",
		"fieldtype": "Section Break",
		"insert_after": "anant_team",
	},
	{
		"fieldname": "anant_checks_required",
		"label": "Inspections Mandatory Before Completion",
		"fieldtype": "Check",
		"insert_after": "anant_team_cb",
		"no_copy": 1,
	},
	{
		"fieldname": "anant_reviews_tab",
		"label": "Reviews and Inspections",
		"fieldtype": "Tab Break",
		"insert_after": "anant_checks_required",
	},
	{
		"fieldname": "anant_review_round",
		"label": "Review Round",
		"fieldtype": "Int",
		"insert_after": "anant_reviews_tab",
		"read_only": 1,
		"no_copy": 1,
	},
	{
		"fieldname": "anant_review_via",
		"label": "Review Levels Completed",
		"fieldtype": "Data",
		"insert_after": "anant_review_round",
		"read_only": 1,
		"hidden": 1,
		"no_copy": 1,
		"description": "Levels the open review round has passed, for example 1. Workflow conditions can read doc.anant_review_via.",
	},
	{
		"fieldname": "anant_rework_count",
		"label": "Rework Count",
		"fieldtype": "Int",
		"default": "0",
		"insert_after": "anant_review_round",
		"read_only": 1,
		"no_copy": 1,
		"description": "Number of times the task was returned for amendment.",
	},
	{
		"fieldname": "anant_first_pass",
		"label": "First-Pass Approved",
		"fieldtype": "Check",
		"default": "0",
		"insert_after": "anant_rework_count",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: approved in review without being returned for amendment. Available to EPS rules.",
	},
	{
		"fieldname": "anant_days_late",
		"label": "Days Overdue at Completion",
		"fieldtype": "Int",
		"default": "0",
		"insert_after": "anant_first_pass",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: days past the due date. Available to EPS rules.",
	},
	{
		"fieldname": "anant_inspections_first_pass",
		"label": "First-Pass Inspections",
		"fieldtype": "Check",
		"default": "0",
		"insert_after": "anant_days_late",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: every first inspection passed (re-inspections excluded). Available to EPS rules.",
	},
	{
		"fieldname": "anant_original_end_date",
		"label": "Original Due Date",
		"fieldtype": "Date",
		"insert_after": "anant_inspections_first_pass",
		"read_only": 1,
		"no_copy": 1,
		"description": "Baseline due date recorded when Expected End Date is first set. Not affected by deadline extensions.",
	},
	{
		"fieldname": "anant_days_early",
		"label": "Days Early at Completion",
		"fieldtype": "Int",
		"default": "0",
		"insert_after": "anant_original_end_date",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: days ahead of the due date. Available to EPS rules.",
	},
	{
		"fieldname": "anant_extension_days_total",
		"label": "Total Extension Days",
		"fieldtype": "Int",
		"default": "0",
		"insert_after": "anant_days_early",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: total approved deadline extension days. Available to EPS rules.",
	},
	{
		"fieldname": "anant_owner_hours",
		"label": "Owner Active Hours",
		"fieldtype": "Float",
		"precision": "2",
		"default": "0",
		"insert_after": "anant_extension_days_total",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: working hours in the In Progress and Amendment Required stages. Working days and hours follow the Anant reviews Service Level Agreement (09:00 to 18:00 when it covers the full day).",
	},
	{
		"fieldname": "anant_wait_hours",
		"label": "Review Wait Hours",
		"fieldtype": "Float",
		"precision": "2",
		"default": "0",
		"insert_after": "anant_owner_hours",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: working hours spent pending review (excluded from owner active hours).",
	},
	{
		"fieldname": "anant_effort_ratio",
		"label": "Effort Ratio",
		"fieldtype": "Float",
		"precision": "2",
		"default": "0",
		"insert_after": "anant_wait_hours",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: Actual Time divided by Expected Time, when both are positive.",
	},
	{
		"fieldname": "anant_downstream_unblocked",
		"label": "Downstream Tasks Unblocked",
		"fieldtype": "Int",
		"default": "0",
		"insert_after": "anant_effort_ratio",
		"read_only": 1,
		"no_copy": 1,
		"description": "Set on completion: number of open dependent tasks fully unblocked.",
	},
	{
		"fieldname": "anant_panel",
		"fieldtype": "HTML",
		"insert_after": "anant_rework_count",
	},
	{
		"fieldname": "anant_former_members",
		"label": "Former Assigned Users",
		"fieldtype": "Small Text",
		"insert_after": "anant_team_cb",
		"read_only": 1,
		"hidden": 1,
		"no_copy": 1,
		"description": "Users previously assigned to this task. They cannot review, inspect or approve it.",
	},
]

# Added only on sites that do not already have a "Manager Remarks" field on Task.
AMENDMENT_REMARKS_FIELD = {
	"fieldname": "anant_amendment_remarks",
	"label": "Amendment Remarks",
	"fieldtype": "Small Text",
	"insert_after": "anant_rework_count",
	"no_copy": 1,
	"description": "Reason for the amendment. Recorded when the task is returned.",
}
AMENDMENT_LABEL = "Amendment Remarks"

# The Task form's connections (Timesheet, Expense Claim, links other apps add) in a tab of their own,
# the last tab on the form, in place of the top of the Details tab.
CONNECTIONS_TAB_FIELD = {
	"fieldname": "anant_connections_tab",
	"label": "Connections",
	"fieldtype": "Tab Break",
	"show_dashboard": 1,
}

QUALITY_ACTION_FIELDS = [
	{
		"fieldname": "anant_section",
		"label": "Source",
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
		"label": "Inspection Type",
		"fieldtype": "Link",
		"options": "DocType",
		"insert_after": "anant_task",
		"read_only": 1,
		"link_filters": '[["DocType","name","in",["Anant Quality Inspection","Anant Safety Inspection"]]]',
	},
	{
		"fieldname": "anant_check",
		"label": "Inspection",
		"fieldtype": "Dynamic Link",
		"options": "anant_check_doctype",
		"insert_after": "anant_check_doctype",
		"read_only": 1,
	},
]

PROJECT_FIELDS = [
	{
		"fieldname": "anant_skip_early_review",
		"label": "Final Approval Only (Skip Earlier Review Levels)",
		"fieldtype": "Check",
		"insert_after": "is_active",
		"description": "Tasks of this project are routed directly to the final review level of the task workflow.",
	},
]

# What each state and step means to Anant, kept on the standard workflow so a customer sets up
# everything in the Workflow builder (Anant's map is filled from these; see workflows.workflow_rows).
WORKFLOW_STATE_FIELDS = [
	{
		"fieldname": "anant_meaning",
		"label": "Status Category (Anant)",
		"fieldtype": "Select",
		"options": "\nTo do\nWorking\nReview\nFinal decision\nInspections\nChanges needed\nDone\nCancelled",
		"insert_after": "allow_edit",
		"description": "Defines how Anant treats this state. Review opens a review round, which Final Decision closes. "
		"Inspections opens the planned inspections, which must be passed. Done and Cancelled close the task.",
	},
	{
		"fieldname": "anant_level_label",
		"label": "Review Level Name (Anant)",
		"fieldtype": "Data",
		"insert_after": "anant_meaning",
		"depends_on": "eval:in_list(['Review', 'Final decision'], doc.anant_meaning)",
	},
	{
		"fieldname": "anant_notify_manager",
		"label": "Notify Managers on Entry (Anant)",
		"fieldtype": "Check",
		"insert_after": "anant_level_label",
	},
]
WORKFLOW_TRANSITION_FIELDS = [
	{
		"fieldname": "anant_reason",
		"label": "Reason Required (Anant)",
		"fieldtype": "Select",
		"options": "\nAsk for a reason\nNo reason",
		"insert_after": "allow_self_approval",
		"description": "Reason required: Amendment Remarks are mandatory and the action is treated as a return for amendment. "
		"Leave blank to let Anant determine this from the action name.",
	},
]
WORKFLOW_FIELDS = [
	{
		"fieldname": "anant_template",
		"label": "Anant Standard Template",
		"fieldtype": "Check",
		"read_only": 1,
		"no_copy": 1,
		"insert_after": "send_email_alert",
	},
]

# Inspection templates are standard Quality Inspection Templates: Anant adds which kind of
# inspection a template is for, its rules and, on each point, the kind of answer it takes.
_ANANT_TEMPLATE = "eval:doc.anant_inspection_type"
_ANANT_PARENT = "eval:parent.anant_inspection_type"
_ANANT_READING = "eval:(doc.parenttype || '').indexOf('Anant ') === 0"
TEMPLATE_FIELDS = [
	{
		"fieldname": "anant_section",
		"label": "Anant",
		"fieldtype": "Section Break",
		"insert_after": "item_quality_inspection_parameter",
		"collapsible": 1,
		"collapsible_depends_on": _ANANT_TEMPLATE,
	},
	{
		"fieldname": "anant_inspection_type",
		"label": "Anant Inspection",
		"fieldtype": "Select",
		"options": "\nQuality\nSafety",
		"insert_after": "anant_section",
		"description": "Makes this template available for Anant quality or safety inspections.",
		"in_standard_filter": 1,
	},
	{
		"fieldname": "anant_disabled",
		"label": "Disabled for New Inspections",
		"fieldtype": "Check",
		"insert_after": "anant_inspection_type",
		"depends_on": _ANANT_TEMPLATE,
	},
	{
		"fieldname": "anant_description",
		"label": "Description",
		"fieldtype": "Small Text",
		"insert_after": "anant_disabled",
		"depends_on": _ANANT_TEMPLATE,
	},
	{
		"fieldname": "anant_quality_plan",
		"label": "Source Quality Plan (QAP)",
		"fieldtype": "Link",
		"options": "Quality Plan",
		"insert_after": "anant_description",
		"read_only": 1,
		"no_copy": 1,
		"description": "The approved QAP this template was created from. It applies only to tasks that match every rule below and belong to the QAP's company.",
		"depends_on": _ANANT_TEMPLATE,
	},
	{
		"fieldname": "anant_rules",
		"label": "Automatic Planning Rules",
		"fieldtype": "Table",
		"options": "Anant Inspection Template Rule",
		"insert_after": "anant_description",
		"depends_on": _ANANT_TEMPLATE,
		"description": "This inspection is planned automatically on new tasks of the selected task types, project types or projects.",
	},
]
TEMPLATE_POINT_FIELDS = [
	{
		"fieldname": "anant_answer_type",
		"label": "Response Type (Anant)",
		"fieldtype": "Select",
		"options": "Reading\nYes or no\nSafe or not safe",
		"default": "Reading",
		"insert_after": "specification",
		"in_list_view": 1,
		"depends_on": _ANANT_PARENT,
	},
	{
		"fieldname": "anant_unit",
		"label": "Unit (Anant)",
		"fieldtype": "Data",
		"insert_after": "max_value",
		"depends_on": _ANANT_PARENT,
	},
	{
		"fieldname": "anant_required",
		"label": "Mandatory (Anant)",
		"fieldtype": "Check",
		"default": "1",
		"insert_after": "anant_unit",
		"depends_on": _ANANT_PARENT,
	},
	{
		"fieldname": "anant_inspection_level",
		"label": "Inspection Level (Anant)",
		"fieldtype": "Select",
		"options": "\nReview\nWitness\nHold",
		"insert_after": "anant_required",
		"depends_on": _ANANT_PARENT,
	},
	{
		"fieldname": "anant_verifying_party",
		"label": "Verifying Party (Anant)",
		"fieldtype": "Select",
		"options": "\nOwn Team\nCustomer\nTPI\nVendor\nJoint (Own + Customer)\nJoint (Own + TPI)\nJoint (Own + Customer + TPI)",
		"insert_after": "anant_inspection_level",
		"depends_on": _ANANT_PARENT,
	},
]
READING_FIELDS = [
	{
		"fieldname": "anant_answer_type",
		"label": "Response Type",
		"fieldtype": "Select",
		"options": "Reading\nYes or no\nSafe or not safe",
		"insert_after": "specification",
		"read_only": 1,
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_unit",
		"label": "Unit",
		"fieldtype": "Data",
		"insert_after": "max_value",
		"read_only": 1,
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_required",
		"label": "Mandatory",
		"fieldtype": "Check",
		"insert_after": "anant_unit",
		"read_only": 1,
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_inspection_level",
		"label": "Inspection Level",
		"fieldtype": "Select",
		"options": "\nReview\nWitness\nHold",
		"insert_after": "anant_required",
		"read_only": 1,
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_verifying_party",
		"label": "Verifying Party",
		"fieldtype": "Select",
		"options": "\nOwn Team\nCustomer\nTPI\nVendor\nJoint (Own + Customer)\nJoint (Own + TPI)\nJoint (Own + Customer + TPI)",
		"insert_after": "anant_inspection_level",
		"read_only": 1,
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_section",
		"label": "Inspector Remarks",
		"fieldtype": "Section Break",
		"insert_after": "reading_10",
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_not_applicable",
		"label": "Not Applicable",
		"fieldtype": "Check",
		"insert_after": "anant_section",
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_severity",
		"label": "Severity",
		"fieldtype": "Select",
		"options": "\nLow\nMedium\nHigh\nCritical",
		"insert_after": "anant_not_applicable",
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_photo",
		"label": "Photo",
		"fieldtype": "Attach Image",
		"insert_after": "anant_severity",
		"depends_on": _ANANT_READING,
	},
	{
		"fieldname": "anant_remarks",
		"label": "Remarks",
		"fieldtype": "Small Text",
		"insert_after": "anant_photo",
		"depends_on": _ANANT_READING,
	},
]

CUSTOM_FIELDS = {
	"Quality Inspection Template": TEMPLATE_FIELDS,
	"Item Quality Inspection Parameter": TEMPLATE_POINT_FIELDS,
	"Quality Inspection Reading": READING_FIELDS,
	"Task": TASK_FIELDS,
	"Quality Action": QUALITY_ACTION_FIELDS,
	"Project": PROJECT_FIELDS,
	"Workflow Document State": WORKFLOW_STATE_FIELDS,
	"Workflow Transition": WORKFLOW_TRANSITION_FIELDS,
	"Workflow": WORKFLOW_FIELDS,
}

# Roles that may create and edit Quality Actions, shipped as Custom DocPerm rows.
QUALITY_ACTION_ROLES = (ROLE_QUALITY, ROLE_SAFETY, ROLE_QUALITY_MGR, ROLE_SAFETY_MGR, ERP_QUALITY_MGR, ERP_SAFETY_MGR)

# "Safety Manager" is not a standard role, so it cannot be in the doctype files. When a site has
# it, it gets the same rights as Anant Safety Manager through Custom DocPerm rows.
SITE_ROLE_PERMS = {ERP_SAFETY_MGR: ("Anant Safety Inspection",)}

# Roles that build inspection templates (Quality Inspection Template and its parameters), and
# roles that read them while inspecting. Custom DocPerm rows, added when missing.
TEMPLATE_DOCTYPES = ("Quality Inspection Template", "Quality Inspection Parameter")
TEMPLATE_EDIT_ROLES = (ROLE_ADMIN, ROLE_PM, ROLE_QUALITY_MGR, ROLE_SAFETY_MGR, ERP_SAFETY_MGR)
TEMPLATE_READ_ROLES = (ROLE_QUALITY, ROLE_SAFETY, ROLE_VIEWER)
FULL_PTYPES = ("read", "write", "create", "report", "print")
READ_PTYPES = ("read", "report", "print")

# Records that only Anant's own services change (they save with ignore_permissions). People read
# them in Desk, but nobody except administrators may create or edit them there or through the
# REST API, so statuses and approvals cannot be set by hand.
SERVICE_DOCTYPES = (
	"Anant Quality Inspection",
	"Anant Safety Inspection",
	"Anant Deadline Extension",
	"Anant Handover",
	"Anant Collaboration Request",
	"Anant Review Round",
)
ADMIN_ROLES = ("System Manager", ROLE_ADMIN)
# Who checked is on permission level 1, which the task's own people cannot read (blind audit).
INSPECTOR_HIDDEN_FROM = ("Anant Team Member", "Anant Viewer")

# Role profiles Anant offers. Created once; never changed afterwards.
ROLE_PROFILES = {
	"Anant Team Member": (ROLE_MEMBER,),
	"Anant Project Manager": (ROLE_PM, "Projects User"),
	"Anant Reviewer": (ROLE_REVIEWER,),
	"Anant Quality Inspector": (ROLE_QUALITY,),
	"Anant Safety Officer": (ROLE_SAFETY,),
	"Anant Quality Manager": (ROLE_QUALITY_MGR,),
	"Anant Safety Manager": (ROLE_SAFETY_MGR,),
	"Anant Viewer": (ROLE_VIEWER,),
	"Anant Administrator": (ROLE_ADMIN,),
}

# Permission rows Anant adds to doctypes it does not own, remembered so uninstall removes exactly
# those (and never rows the site made itself).
ADDED_PERMS_KEY = "anant_added_perms"
# DocTypes whose standard permission rows Frappe copied into Custom DocPerm because Anant added the
# first custom row (audit F-08): uninstall gives them back their standard rows
COPIED_PERMS_KEY = "anant_copied_standard_perms"
PERM_COLUMNS = (
	"role", "permlevel", "if_owner", "select", "read", "write", "create", "delete", "submit",
	"cancel", "amend", "report", "export", "import", "share", "print", "email",
)

WORKFLOW_STATES = {
	"To Do": "",
	"Working": "Primary",
	"Submitted for Review": "Info",
	"Inspection Pending": "Warning",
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
	"Send for Inspection",
	"Mark Complete",
	"Cancel Task",
]


def before_install():
	check_versions()
	check_quality_plan_name()


def check_versions():
	major = int(frappe.__version__.split(".")[0])
	if major != SUPPORTED_MAJOR:
		frappe.throw(
			_("Anant requires Frappe version {0}. This site is running {1}.").format(
				SUPPORTED_MAJOR, frappe.__version__
			)
		)
	if "erpnext" not in frappe.get_installed_apps():
		frappe.throw(_("Install the Projects app before Anant."))


def check_quality_plan_name():
	"""Quality Plan has no "Anant" in its name, so a site may have made a doctype of the same name itself.
	Syncing Anant's over it would change that one's fields: stop before anything is touched."""
	names = ("Quality Plan", "Quality Plan Point", "Quality Plan Template Link")
	for name in frappe.get_all("DocType", filters={"name": ["in", names], "module": ["!=", "Anant"]}, pluck="name"):
		frappe.throw(
			_("This site already has another DocType called {0}. Rename it before installing or updating Anant.").format(
				name
			)
		)


def after_install():
	setup()
	email_anant_notifications()
	setup_default_access()
	from anant.services import connected_apps, quality_menu

	connected_apps.catch_up_installed()
	setup_service_levels()
	setup_extension_workflow()
	quality_menu.arrange()
	_bring_in_tasks()


def after_migrate():
	setup()
	_bring_in_tasks()


def _bring_in_tasks():
	from anant.services import backfill

	try:
		backfill.enqueue()  # only when tasks lack a stage, a team or their shares
	except Exception:
		# no background workers (e.g. during a fresh install): the next bench migrate queues it again
		frappe.log_error(title="Anant: could not queue bringing in existing tasks")


def setup():
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	setup_amendment_remarks()
	setup_connections_tab()
	ensure_roles()
	ensure_role_profiles()
	setup_settings()
	ensure_notification_type()
	setup_quality_action_permissions()
	setup_template_permissions()
	setup_site_role_permissions()
	lock_service_doctypes()
	setup_project_access()
	setup_settings_page_roles()
	setup_workflow_templates()
	mark_workflow_templates()
	set_template_meanings()
	add_indexes()
	frappe.db.commit()
	adopt_workflow()


SETTINGS_PAGE = "anant-settings"


def setup_settings_page_roles():
	"""Only people who may set Anant up see the Settings page and its sidebar link. The page itself
	allows the roles that have that permission out of the box; any other role given it in Role
	Permission Manager is added through the page's Custom Role (the record "Role Permission for
	Page and Report" edits), kept to exactly the roles that have the permission."""
	from anant.constants import CAN_SETUP
	from anant.services.access import clear_cache, roles_with

	if not frappe.db.exists("Page", SETTINGS_PAGE):
		return
	clear_cache()
	shipped = set(frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": SETTINGS_PAGE}, pluck="role"))
	extra = sorted(roles_with(CAN_SETUP) - shipped)
	name = frappe.db.get_value("Custom Role", {"page": SETTINGS_PAGE})
	if not extra:
		if name:
			frappe.delete_doc("Custom Role", name, ignore_permissions=True, force=True)
		return
	doc = frappe.get_doc("Custom Role", name) if name else frappe.new_doc("Custom Role")
	if name and sorted(r.role for r in doc.roles) == extra:
		return
	doc.page = SETTINGS_PAGE
	doc.set("roles", [{"role": r} for r in extra])
	doc.save(ignore_permissions=True)


def mark_workflow_templates():
	"""Flag Anant's ready-made workflows, so screens tell them from a customer's own (never by name)."""
	if not frappe.get_meta("Workflow").has_field("anant_template"):
		return
	for name in workflow_templates():
		if frappe.db.exists("Workflow", name) and not frappe.db.get_value("Workflow", name, "anant_template"):
			frappe.db.set_value("Workflow", name, "anant_template", 1, update_modified=False)
			frappe.clear_document_cache("Workflow", name)


def set_template_meanings():
	"""Give Anant's ready-made workflows their meanings (Meaning in Anant on each state), so they
	open in the Workflow builder ready to use or duplicate. Only inactive ones that have none: a
	live workflow's meanings are the administrator's."""
	from anant.services import workflows

	if not workflows.meanings_supported():
		return
	for name in workflow_templates():
		if not frappe.db.exists("Workflow", name) or frappe.db.get_value("Workflow", name, "is_active"):
			continue
		wf = frappe.get_doc("Workflow", name)
		if workflows.has_meanings(wf):
			continue
		wf_map = workflows.build_map(name, workflows.suggested_rows(name))
		if wf_map and not workflows.check_map_fatal(wf_map):
			workflows.write_meanings(wf_map)
	workflows.clear_meta_cache()


def setup_amendment_remarks():
	"""Show the site's "Manager Remarks" field as "Amendment Remarks", or add Anant's own field on
	sites that do not have one. Labels change through Property Setters, so the field and its data
	stay as they are."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	from anant.services.reviews import SITE_REMARKS_FIELD

	meta = frappe.get_meta("Task")
	if meta.has_field(SITE_REMARKS_FIELD):
		targets = [SITE_REMARKS_FIELD]
		fields = [f.fieldname for f in meta.fields]
		pos = fields.index(SITE_REMARKS_FIELD)
		for f in reversed(meta.fields[:pos]):
			if f.fieldtype in ("Section Break", "Tab Break"):
				if (f.label or "").strip().lower() == "manager remarks":
					targets.append(f.fieldname)
				break
		for fieldname in targets:
			if meta.get_field(fieldname).label != AMENDMENT_LABEL:
				make_property_setter(
					"Task", fieldname, "label", AMENDMENT_LABEL, "Data", validate_fields_for_doctype=False
				)
	else:
		create_custom_fields({"Task": [AMENDMENT_REMARKS_FIELD]}, ignore_validate=True)
	frappe.clear_cache(doctype="Task")


def setup_connections_tab():
	"""Add the Connections tab once, after whatever field is last on Task when it is made, so it
	follows other apps' tabs too. Never moved again: a place picked in Customize Form stays, and a site
	that already shows its connections in another tab is left alone."""
	if frappe.db.exists("Custom Field", {"dt": "Task", "fieldname": CONNECTIONS_TAB_FIELD["fieldname"]}):
		return
	meta = frappe.get_meta("Task", cached=False)
	if any(f.fieldtype == "Tab Break" and f.get("show_dashboard") for f in meta.fields):
		return
	last = meta.fields[-1].fieldname if meta.fields else None
	create_custom_fields({"Task": [{**CONNECTIONS_TAB_FIELD, "insert_after": last}]}, ignore_validate=True)
	frappe.clear_cache(doctype="Task")


def _drop_anant_remarks_field():
	name = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": "anant_amendment_remarks"})
	if name:
		frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def adopt_workflow():
	"""Use the site's Task workflow straight away (see workflows.adopt_workflow)."""
	from anant.services import workflows

	try:
		workflows.adopt_workflow()
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Anant could not set up the task workflow on its own")
	try:
		workflows.sync_kanban_board()  # the board shows the workflow's own states
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Anant could not update the Anant Stages board")


def ensure_roles():
	"""Create any of Anant's roles that are missing (they are made here, not shipped as fixtures,
	so a site's own edits to them survive migrate)."""
	for role in ANANT_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


# Lookups the hourly service-level job, morning summary, and big-team boards make at scale.
ACTIVITY_INDEXES = (
	("activity_type", "reference_doctype", "reference_name"),
	("activity_type", "user", "on"),
	("task", "activity_type", "on"),
)

COMPOSITE_INDEXES = (
	("Task", ("anant_stage", "company", "exp_end_date")),
	("Task", ("project", "anant_stage")),
	("Anant Task Member", ("user", "parenttype", "parent")),
	("Anant Task Member", ("parent", "member_role")),
	("Anant Review Round", ("task", "status", "round_no")),
)


def add_indexes():
	for fields in ACTIVITY_INDEXES:
		# "on" is an SQL keyword, so every column is quoted
		frappe.db.add_index(
			"Anant Activity", [f"`{f}`" for f in fields], index_name="anant_" + "_".join(fields)
		)
	for doctype, fields in COMPOSITE_INDEXES:
		if not frappe.db.table_exists(doctype):
			continue
		meta = frappe.get_meta(doctype)
		if not all(meta.has_field(f) or f in ("parent", "parenttype") for f in fields):
			continue
		frappe.db.add_index(
			doctype, [f"`{f}`" for f in fields], index_name="anant_" + "_".join(fields)
		)


def ensure_role_profiles():
	"""Anant's role profiles, made only when missing. A site may change them freely afterwards."""
	for name, roles in ROLE_PROFILES.items():
		if frappe.db.exists("Role Profile", name):
			continue
		roles = [r for r in roles if frappe.db.exists("Role", r)]
		frappe.get_doc(
			{"doctype": "Role Profile", "role_profile": name, "roles": [{"role": r} for r in roles]}
		).insert(ignore_permissions=True)


def _add_perm(doctype: str, role: str, ptypes) -> None:
	"""A Custom DocPerm row (level 0) for role on doctype, remembered for uninstall."""
	from frappe.permissions import add_permission, update_permission_property

	note_copied_perms(doctype)
	add_permission(doctype, role, 0)
	for ptype in ptypes:
		update_permission_property(doctype, role, 0, ptype, 1, validate=False)
	note_added_perm(doctype, role)


def note_copied_perms(doctype: str) -> None:
	"""Before the first Custom DocPerm row on doctype: Frappe is about to copy its standard rows into
	Custom DocPerm, so remember it for uninstall."""
	if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
		copied = _copied_perms()
		if doctype not in copied:
			frappe.db.set_default(COPIED_PERMS_KEY, frappe.as_json(copied + [doctype]))


def note_added_perm(doctype: str, role: str) -> None:
	added = _added_perms()
	if [doctype, role] not in added:
		added.append([doctype, role])
		frappe.db.set_default(ADDED_PERMS_KEY, frappe.as_json(added))


def _copied_perms() -> list:
	try:
		return frappe.parse_json(frappe.db.get_default(COPIED_PERMS_KEY) or "[]") or []
	except Exception:
		return []


def _perm_rows(doctype: str, table: str) -> set:
	return {
		tuple(r.get(c) or 0 for c in PERM_COLUMNS)
		for r in frappe.get_all(table, filters={"parent": doctype}, fields=list(PERM_COLUMNS))
	}


def custom_perms_are_standard(doctype: str) -> bool:
	"""The Custom DocPerm rows left on doctype are exactly its standard rows (nobody changed them)."""
	return _perm_rows(doctype, "Custom DocPerm") == _perm_rows(doctype, "DocPerm")


def restore_standard_perms():
	"""Uninstall: a doctype whose standard rows were copied when Anant added its first row, and
	whose remaining rows still equal the standard ones, goes back to following the standard rows
	(including changes later versions ship)."""
	for doctype in _copied_perms():
		if frappe.db.exists("DocType", doctype) and custom_perms_are_standard(doctype):
			frappe.db.delete("Custom DocPerm", {"parent": doctype})
			frappe.clear_cache(doctype=doctype)
	frappe.db.set_default(COPIED_PERMS_KEY, None)


def _added_perms() -> list:
	try:
		return frappe.parse_json(frappe.db.get_default(ADDED_PERMS_KEY) or "[]") or []
	except Exception:
		return []


def setup_site_role_permissions():
	for role, doctypes in SITE_ROLE_PERMS.items():
		if not frappe.db.exists("Role", role):
			continue
		for doctype in doctypes:
			if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0}):
				continue
			_add_perm(doctype, role, READ_PTYPES if doctype in SERVICE_DOCTYPES else FULL_PTYPES)


def lock_service_doctypes():
	"""Where a site keeps its own permission rows (Custom DocPerm) for Anant's service records,
	bring them in line with the doctype files: read only for everyone but administrators, and the
	inspector field readable only by people who are not on the task's team."""
	reverted = []
	for doctype in SERVICE_DOCTYPES:
		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype},
			fields=["name", "role", "permlevel", "write", "create", "delete", "if_owner"],
		)
		if not rows:
			continue
		for r in rows:
			if r.role not in ADMIN_ROLES and r.permlevel == 0 and (r.write or r.create or r.delete or r.if_owner):
				frappe.db.set_value(
					"Custom DocPerm", r.name, {"write": 0, "create": 0, "delete": 0, "if_owner": 0}, update_modified=False
				)
				reverted.append(f"{doctype}: {r.role}")
		if doctype in ("Anant Quality Inspection", "Anant Safety Inspection"):
			have = {(r.role, r.permlevel) for r in rows}
			for r in rows:
				if r.permlevel == 0 and r.role not in INSPECTOR_HIDDEN_FROM and (r.role, 1) not in have:
					frappe.get_doc(
						{
							"doctype": "Custom DocPerm",
							"parent": doctype,
							"parenttype": "DocType",
							"parentfield": "permissions",
							"role": r.role,
							"permlevel": 1,
							"read": 1,
							"write": 1 if r.role in ADMIN_ROLES else 0,
						}
					).insert(ignore_permissions=True)
					have.add((r.role, 1))
		frappe.clear_cache(doctype=doctype)
	if reverted:
		# kept on purpose (only Anant's own services may change these records), but never silently
		frappe.log_error(
			title="Anant set its service records back to read only",
			message="Migrate removed write, create or delete from these permission rows:\n" + "\n".join(reverted),
		)


def setup_settings():
	"""Switch every feature on for a new site (one that has never saved Anant Settings). A site's
	own choices are left alone."""
	if frappe.db.exists("Singles", {"doctype": "Anant Settings"}):
		return
	settings = frappe.get_doc("Anant Settings")
	for f in FEATURES:
		settings.set(f, 1)
	settings.email_notifications = 1
	# company rule: connected apps sync once installed (switch off here)
	settings.sync_techo_solar = 1
	settings.sync_rcc = 1
	settings.sync_techo_eps = 1
	settings.flags.ignore_permissions = True
	settings.save()


def ensure_notification_type():
	"""Anant's own Notification Type (Frappe 16), made when missing. A site may switch it off."""
	from anant.services.activity import NOTIFICATION_TYPE

	if not frappe.db.exists("DocType", "Notification Type") or frappe.db.exists("Notification Type", NOTIFICATION_TYPE):
		return
	frappe.get_doc({"doctype": "Notification Type", "type_name": NOTIFICATION_TYPE, "enabled": 1}).insert(
		ignore_permissions=True
	)


def email_anant_notifications():
	"""Tick Anant under Email notifications for people whose Notification Settings were made before
	Anant was installed (people added later get every enabled type ticked by Frappe). Run on
	install and by a patch, never on migrate, so someone who unticks it stays unticked."""
	from anant.services.activity import NOTIFICATION_TYPE

	ensure_notification_type()
	if not frappe.db.exists("Notification Type", NOTIFICATION_TYPE):
		return
	if not frappe.get_meta("Notification Settings").has_field("email_notification_types"):
		return
	for name in frappe.get_all("Notification Settings", pluck="name"):
		settings = frappe.get_doc("Notification Settings", name)
		if any(r.notification_type == NOTIFICATION_TYPE for r in settings.email_notification_types):
			continue
		settings.append("email_notification_types", {"notification_type": NOTIFICATION_TYPE})
		settings.flags.ignore_permissions = True
		settings.save()


def setup_extension_workflow():
	"""On a new site only: the ready-made approval workflow for requests for more time."""
	from anant.services import extension_flow

	extension_flow.setup_workflow()


def setup_service_levels():
	"""On a new site only: a Service Level Agreement for each kind of waiting record, the
	Notifications that tell managers when one runs late, and the task reminders (switched off)."""
	from anant.services import sla

	sla.setup_service_levels()
	sla.setup_task_reminders()


def setup_default_access():
	"""On a new site only: give the default roles Anant's permissions on Task ("work" and
	"assign_users"). The permissions on Anant's own doctypes come with their doctype files. Never run
	on migrate, so permissions taken away in Role Permission Manager stay taken away."""
	from anant.constants import ACCESS_RULES, DEFAULT_ACCESS_ROLES
	from anant.services.access import grant

	for key, roles in DEFAULT_ACCESS_ROLES.items():
		if ACCESS_RULES[key][0].startswith("Anant "):
			continue
		for role in roles:
			if frappe.db.exists("Role", role):
				grant(key, role)
	setup_project_access()


def setup_template_permissions():
	for doctype in TEMPLATE_DOCTYPES:
		for roles, ptypes in ((TEMPLATE_EDIT_ROLES, FULL_PTYPES), (TEMPLATE_READ_ROLES, READ_PTYPES)):
			for role in roles:
				if not frappe.db.exists("Role", role):
					continue
				if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0}):
					continue
				_add_perm(doctype, role, ptypes)


def setup_quality_action_permissions():
	for role in QUALITY_ACTION_ROLES:
		if not frappe.db.exists("Role", role):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": "Quality Action", "role": role, "permlevel": 0}):
			continue
		_add_perm("Quality Action", role, FULL_PTYPES)


def setup_project_access():
	"""Changing a task's status checks "select" permission on its Project. Every role that has an
	Anant permission gets select and read on Project (limited by User Permissions as usual), so team
	members can move their own tasks. Added as Custom DocPerm rows, visible in Role Permission
	Manager. Runs again when Anant gives a permission, and on migrate."""
	from anant.services.access import access_roles, role_may_have_access

	roles = set(ANANT_ROLES)
	for key_roles in access_roles().values():
		roles |= key_roles
	roles.discard("System Manager")
	for role in sorted(roles):
		# never Guest, All or roles without desk access
		if not role_may_have_access(role):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": "Project", "role": role, "permlevel": 0}):
			continue
		_add_perm("Project", role, ("select", "read"))
	setup_request_read_access()


def setup_request_read_access():
	"""A request for more time moves through a standard Workflow, which checks that the person
	taking a step can read the request. Roles that decide, work on tasks or take a step in that
	workflow get read on it (rows are still limited to their own tasks unless they decide; see
	permissions.py)."""
	from anant.constants import CAN_DECIDE, CAN_WORK
	from anant.services import extension_flow
	from anant.services.access import access_roles, clear_cache, role_may_have_access

	clear_cache()
	held = access_roles()
	wf = extension_flow.workflow()
	in_workflow = {t.allowed for t in wf.transitions} if wf else set()
	for role in sorted(held.get(CAN_DECIDE, set()) | held.get(CAN_WORK, set()) | in_workflow):
		if not role_may_have_access(role):
			continue
		meta = frappe.get_meta("Anant Deadline Extension")
		if any(p.role == role and not p.permlevel and p.read for p in meta.permissions):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": "Anant Deadline Extension", "role": role, "permlevel": 0}):
			frappe.db.set_value(
				"Custom DocPerm", {"parent": "Anant Deadline Extension", "role": role, "permlevel": 0}, "read", 1
			)
			frappe.clear_cache(doctype="Anant Deadline Extension")
			continue
		_add_perm("Anant Deadline Extension", role, ("read",))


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
			# a reinstall finds the templates already there; make sure their state column is too,
			# and that steps added in later versions (more roles) are there
			wf = frappe.get_doc("Workflow", name)
			have = {(t.state, t.action, t.next_state, t.allowed) for t in wf.transitions}
			missing = [t for t in spec["transitions"] if t not in have and frappe.db.exists("Role", t[3])]
			for state, action, next_state, role in missing:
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
			if missing:
				wf.flags.ignore_permissions = True
				wf.save()
			else:
				wf.create_custom_field_for_workflow_state()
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
			if not frappe.db.exists("Role", role):
				continue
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
	"""Each step is listed once per role that may take it (that is how workflows give a
	step to more than one role): Anant's own roles and the standard Projects User / Projects Manager."""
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
	states_checks = states_review[:3] + [("Inspection Pending", "Pending Review")] + states_review[3:]
	t_checks = [
		("To Do", "Start", "Working", tm),
		("Working", "Submit for Review", "Submitted for Review", tm),
		("Submitted for Review", "Send for Inspection", "Inspection Pending", pm),
		("Submitted for Review", "Send Back", "Changes Needed", pm),
		("Inspection Pending", "Mark Complete", "Completed", pm),
		("Inspection Pending", "Send Back", "Changes Needed", pm),
		("Changes Needed", "Resubmit", "Submitted for Review", tm),
		("To Do", "Cancel Task", "Cancelled", pm),
		("Working", "Cancel Task", "Cancelled", pm),
	]
	erp = {tm: "Projects User", pm: "Projects Manager"}

	def with_erp_roles(steps):
		return [row for s in steps for row in (s, (*s[:3], erp[s[3]]))]

	return {
		"Anant Simple": {"states": states_simple, "transitions": with_erp_roles(t_simple)},
		"Anant With Review": {"states": states_review, "transitions": with_erp_roles(t_review)},
		"Anant With Review and Inspections": {"states": states_checks, "transitions": with_erp_roles(t_checks)},
	}


def remove_site_records():
	"""The Service Level Agreements, Notifications and the request approval workflow Anant made
	for its own doctypes go with them (the standard hourly job would otherwise look for tables
	that are gone). The task reminders go too."""
	from anant.services import extension_flow, sla

	for name in frappe.get_all("Service Level Agreement", filters={"document_type": ["in", list(sla.WAITS)]}, pluck="name"):
		frappe.delete_doc("Service Level Agreement", name, ignore_permissions=True, force=True)
	for name in frappe.get_all(
		"Notification",
		filters={"document_type": ["in", list(sla.WAITS)]},
		pluck="name",
	) + [n for n in sla.REMINDERS if frappe.db.exists("Notification", n)]:
		frappe.delete_doc("Notification", name, ignore_permissions=True, force=True)
	for name in frappe.get_all("Workflow", filters={"document_type": extension_flow.DOCTYPE}, pluck="name"):
		frappe.delete_doc("Workflow", name, ignore_permissions=True, force=True)


def remove_permission_types():
	"""Anant's Permission Types ("decide", "work", ...) and the permission columns they added."""
	import os

	folder = frappe.get_app_path("anant", "anant", "permission_type")
	names = [n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n)) and not n.startswith("_")]
	in_migrate = frappe.flags.in_migrate
	frappe.flags.in_migrate = True  # Frappe only lets Permission Types change while syncing
	try:
		for name in names:
			if frappe.db.exists("Permission Type", name):
				frappe.delete_doc("Permission Type", name, ignore_permissions=True, force=True)
	finally:
		frappe.flags.in_migrate = in_migrate


def before_uninstall():
	"""Remove what Anant added to standard doctypes. Anant's own records go with its doctypes."""
	_drop_anant_remarks_field()
	name = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": CONNECTIONS_TAB_FIELD["fieldname"]})
	if name:
		frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	frappe.db.delete(
		"Property Setter",
		{"doc_type": "Task", "property": "label", "value": AMENDMENT_LABEL},
	)
	for doctype, fields in CUSTOM_FIELDS.items():
		for f in fields:
			name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": f["fieldname"]})
			if name:
				frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	# permission rows Anant added on other doctypes (custom and roles included), plus any
	# row for Anant's own roles there
	for doctype, role in _added_perms():
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0})
	for doctype in ("Quality Action", "Project", *TEMPLATE_DOCTYPES):
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": ["in", list(ANANT_ROLES)]})
	frappe.db.set_default(ADDED_PERMS_KEY, None)
	restore_standard_perms()
	for name in ROLE_PROFILES:
		if frappe.db.exists("Role Profile", name) and not frappe.db.exists("User", {"role_profile_name": name}):
			frappe.delete_doc("Role Profile", name, ignore_permissions=True, force=True)
	remove_site_records()
	remove_permission_types()
	frappe.clear_cache(doctype="Task")
	frappe.clear_cache(doctype="Quality Action")
	frappe.clear_cache(doctype="Project")
