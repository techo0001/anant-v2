"""Other Techo apps that write Anant tasks.

Techo Solar makes and moves Tasks for its field records (snags, work permits, approvals). It never
imports Anant: it looks up `sync_on` and `save_task` here by name (techo_solar/connected_apps.py) and
works without them. Each app has its own switch in Anant Settings, off until an administrator turns
it on, so installing an app or running migrate never starts a sync by itself.

Tasks written this way keep Anant's rules:
- a new task always gets a Task Owner: the person who made the record, else the user the app acts as;
- with a Task workflow active, the app never moves the workflow; the step it reports is written to
  the Activity log, and people move the task with the workflow as usual;
- with no workflow, the stage moves only if Anant's own checks allow it (inspections, safety stops,
  dependencies, amendment remarks). When they don't, the other values are still saved, the stage
  stays where it is and the reason is written to the Activity log.

The Task form also shows site alerts from Techo Solar (a Stop Work Order in force, a grid shutdown,
open condition alerts at the task's plant site), read with the person's own permissions.
"""

import frappe
from frappe import _
from frappe.utils import today

from anant.constants import STAGE_TASK_STATUS, STAGES
from anant.services import activity, team
from anant.services.settings import feature_on
from anant.services.stage_map import state_field

# app -> (its switch in Anant Settings, the name people see)
CONNECTED_APPS = {"techo_solar": ("sync_techo_solar", "Techo Solar")}

# Task fields a connected app never writes: the team, the stage and status (moved with `stage`
# only), the workflow state, and what decides which of Anant's rules apply to the task.
KEEP_OUT = {"status", "is_template", "template_task", "depends_on", "docstatus", "name", "doctype"}

ACTIVITY_TYPE = "Connected app"


def _installed(app: str) -> bool:
	return app in frappe.get_installed_apps()


def sync_on(app: str) -> bool:
	"""Is task sync with this app switched on in Anant Settings (and the app installed)?"""
	entry = CONNECTED_APPS.get(app)
	return bool(entry and _installed(app) and feature_on(entry[0]))


def app_label(app: str) -> str:
	return CONNECTED_APPS[app][1] if app in CONNECTED_APPS else app


def _writable(values: dict | None) -> dict:
	meta = frappe.get_meta("Task")
	wf_field = state_field()
	return {
		k: v
		for k, v in (values or {}).items()
		if k not in KEEP_OUT and not k.startswith("anant_") and k != wf_field and meta.has_field(k)
	}


def _owner(owner: str | None, reference) -> str:
	"""The Task Owner of a new task: who the app named, else who made the record, else the user the
	app acts as. Guests and disabled users never own a task."""
	for user in (owner, getattr(reference, "owner", None), frappe.session.user):
		if user and user != "Guest" and frappe.db.get_value("User", user, "enabled"):
			return user
	frappe.throw(_("No enabled user to own this task."), title=_("Task Owner needed"))


def save_task(
	app: str,
	values: dict,
	*,
	task: str | None = None,
	stage: str | None = None,
	owner: str | None = None,
	note: str | None = None,
	reference=None,
) -> str | None:
	"""Make or update a Task for a record of a connected app. Returns the task name, or None when
	sync with that app is off.

	stage: the Anant stage the app's record has reached (one of constants.STAGES), if any.
	reference: the app's record, linked from the Activity log line.
	"""
	if not sync_on(app):
		return None
	if stage and stage not in STAGES:
		frappe.throw(_("Unknown stage {0}.").format(stage))
	label = app_label(app)
	values = _writable(values)
	workflow_on = bool(state_field())
	doc = _prepare(app, values, task, owner, reference)
	move = bool(stage) and not workflow_on
	if move:
		if doc.is_new():
			doc.status = STAGE_TASK_STATUS[stage]
		elif doc.anant_stage != stage:
			doc.anant_stage = stage  # validate turns it into the matching Task status, through Anant's checks
		else:
			move = False

	refused = None
	if move and not doc.is_new():
		frappe.db.savepoint("anant_connected_app")
		try:
			doc.save(ignore_permissions=True)
		except (frappe.ValidationError, frappe.PermissionError) as e:
			frappe.db.rollback(save_point="anant_connected_app")
			frappe.clear_last_message()
			refused = str(e) or _("Anant's checks did not allow it")
			doc = _prepare(app, values, task, owner, reference)
			doc.save(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)

	if refused:
		summary = _("{0} asked to move the task to {1}. It stays at {2}: {3}").format(
			label, _(stage), _(doc.anant_stage or ""), refused
		)
	elif stage and workflow_on:
		summary = _("{0}: {1}. The task workflow was not moved; use the workflow to move the task.").format(
			label, note or _(stage)
		)
	elif note:
		summary = _("{0}: {1}").format(label, note)
	else:
		summary = None
	if summary:
		activity.log(doc, ACTIVITY_TYPE, summary[:1000], reference=reference)
	return doc.name


def _prepare(app: str, values: dict, task: str | None, owner: str | None, reference):
	doc = frappe.get_doc("Task", task) if task else frappe.new_doc("Task")
	doc.update(values)
	doc.flags.from_connected_app = app
	if doc.is_new() and not team.task_owner(doc):
		doc.append(
			"anant_team",
			{
				"user": _owner(owner, reference),
				"member_role": team.OWNER,
				"share": 100,
				"joined_on": today(),
				"joined_via": "Assigned",
			},
		)
	return doc


# ---------------------------------------------------------------- site alerts on the Task form

# Techo Solar records at a plant site that people working on its tasks should know about.
SITE_ALERTS = (
	("Stop Work Order", {"status": "In force"}, "red"),
	("Grid Shutdown", {"status": ["in", ["Approved / LC issued", "Shutdown active"]]}, "yellow"),
	("CBM Alert", {"status": ["in", ["Open", "Acknowledged", "In Progress"]]}, "yellow"),
)


def _alert_label(doctype: str) -> str:
	return {
		"Stop Work Order": _("Stop Work Order in force at this site"),
		"Grid Shutdown": _("Grid shutdown approved or under way at this site"),
		"CBM Alert": _("Open equipment condition alerts at this site"),
	}[doctype]


def site_alerts(task) -> list[dict]:
	"""Open Techo Solar alerts at the task's plant site that the person may read."""
	site = task.get("techo_site")
	if not site or not sync_on("techo_solar"):
		return []
	out = []
	for doctype, filters, colour in SITE_ALERTS:
		if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
			continue
		if not frappe.get_meta(doctype).has_field("site"):
			continue
		names = frappe.get_list(
			doctype, filters={"site": site, **filters}, pluck="name", order_by="modified desc", limit_page_length=5
		)
		if names:
			out.append({"doctype": doctype, "names": names, "colour": colour, "label": _alert_label(doctype)})
	return out
