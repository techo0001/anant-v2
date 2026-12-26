app_name = "anant"
app_title = "Anant"
app_publisher = "Techo ERP"
app_description = "Task teams, reviews, quality and safety inspections, deadline extensions, hand overs and collaboration on top of Projects"
app_email = "info@techo.net.in"
app_license = "mit"

# Anant depends only on standard Frappe and its Projects app.
required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "anant",
		"logo": "/assets/anant/images/anant-logo.svg",
		"title": "Anant",
		"route": "/desk/anant",
		"has_permission": "anant.api.home.can_open_anant",
	}
]

# Assets ------------------------------------------------------------------
app_include_js = "anant.bundle.js"
app_include_css = "anant.bundle.css"

# Extends the standard Task form (no form override).
doctype_js = {"Task": "public/js/task.js", "Quality Action": "public/js/quality_action.js"}
doctype_list_js = {"Task": "public/js/task_list.js"}

# Install ------------------------------------------------------------------
before_install = "anant.install.before_install"
after_install = "anant.install.after_install"
after_migrate = "anant.install.after_migrate"
before_uninstall = "anant.install.before_uninstall"
# a connected Techo app installed later catches up with Anant (services/connected_apps.py)
after_app_install = "anant.services.connected_apps.after_app_install"

boot_session = "anant.api.home.boot_session"

# Each request and background job is a new action for "one notification per person per record"
# (see anant.services.activity.notify).
before_request = ["anant.services.activity.forget_notified"]
before_job = ["anant.services.activity.forget_notified"]

# Roles and role profiles are created by anant.install.setup() only when missing, so a site's
# own edits to them survive bench migrate (fixtures would overwrite them).

# Document events ----------------------------------------------------------
# One handler module per doctype. anant.events.task calls the feature modules in a fixed order.
doc_events = {
	"Task": {
		"validate": "anant.events.task.validate",
		"after_insert": "anant.events.task.after_insert",
		"on_update": "anant.events.task.on_update",
		"on_trash": "anant.events.task.on_trash",
	},
	"ToDo": {
		"after_insert": "anant.services.team.on_todo_change",
		"on_update": "anant.services.team.on_todo_change",
	},
	"Workflow": {
		"on_update": [
			"anant.services.workflows.on_workflow_update",
			"anant.services.extension_flow.on_workflow_update",
		],
	},
	# Anant's inspection templates are standard Quality Inspection Templates
	"Quality Inspection Template": {
		"validate": "anant.services.templates.validate_template",
	},
	# a role given an Anant permission in Role Permission Manager gets the Project access it needs
	"Custom DocPerm": {
		"after_insert": "anant.services.access.on_permission_change",
		"on_update": "anant.services.access.on_permission_change",
	},
	"Anant Quality Inspection": {
		"validate": "anant.services.checks.on_check_validate",
		"on_update": "anant.services.checks.on_check_update",
	},
	"Anant Safety Inspection": {
		"validate": "anant.services.checks.on_check_validate",
		"on_update": "anant.services.checks.on_check_update",
	},
	"Timesheet": {
		"on_submit": "anant.services.quality_marks.on_timesheet_change",
		"on_cancel": "anant.services.quality_marks.on_timesheet_change",
	},
}

# Row-level access to Anant's records in Desk and the REST API (see anant/permissions.py).
permission_query_conditions = {
	"Anant Quality Inspection": "anant.permissions.quality_check_query",
	"Anant Quality Plan": "anant.permissions.quality_plan_query",
	"Anant Safety Inspection": "anant.permissions.safety_check_query",
	"Anant Review Round": "anant.permissions.review_round_query",
	"Anant Deadline Extension": "anant.permissions.extension_query",
	"Anant Handover": "anant.permissions.handover_query",
	"Anant Collaboration Request": "anant.permissions.collaboration_query",
	"Anant Activity": "anant.permissions.activity_query",
}
has_permission = {
	doctype: "anant.permissions.has_permission"
	for doctype in (
		"Anant Quality Inspection",
		"Anant Quality Plan",
		"Anant Safety Inspection",
		"Anant Review Round",
		"Anant Deadline Extension",
		"Anant Handover",
		"Anant Collaboration Request",
		"Anant Activity",
	)
}

# The activity log never blocks deleting a task, and outlives it (on_trash keeps it).
ignore_links_on_delete = ["Anant Activity", "Anant Task Share"]

# Performance points (EPS) will plug in later by reading the Anant Activity log.

# Service levels are standard Service Level Agreements (their hourly job marks late records), and
# alerts and reminders are standard Notifications. Anant's one job: Out of office roles start on
# a period's first day and come off after its last.
scheduler_events = {"daily": ["anant.services.delegation_roles.daily"]}

# Used by the check certificates: the inspector's name, or "Assigned inspector" under blind audit.
jinja = {"methods": ["anant.services.checks.anant_inspector_name", "anant.services.templates.anant_reading"]}
