"""Tasks made and updated by other apps (Techo Solar for now).

Another app never writes a Task itself when Anant is installed: it calls `save_task`, so the task
gets a Task Owner, Anant's checks run the way they do for Anant's own flows, and the switch in
Anant Settings can stop it. Anant does not import the other app; the other app looks for this
module and works without it when Anant is not installed.

With an active Task workflow, another app never moves the workflow state: the task's people and
reviewers keep doing that. The other app's step is shown on the task and in the Activity log.
With no workflow, the task's status follows the step.
"""

import frappe
from frappe import _
from frappe.utils import cint

from anant.constants import STAGE_TASK_STATUS, STAGES

# app -> (switch in Anant Settings, name people see)
APPS = {"techo_solar": ("sync_techo_solar", "Techo Solar")}


def sync_on(app: str) -> bool:
	"""Is syncing with this app switched on in Anant Settings? On until someone turns it off."""
	field = (APPS.get(app) or (None, None))[0]
	if not field:
		return False
	row = frappe.db.sql("select value from tabSingles where doctype='Anant Settings' and field=%s", field)
	value = row[0][0] if row else None
	return True if value is None else bool(cint(value))


def _active_workflow() -> bool:
	from anant.services.stage_map import state_field

	return bool(state_field())


def _usable_owner(user: str | None) -> str | None:
	if not user or user in ("Guest", "Administrator"):
		return None
	if not frappe.db.get_value("User", {"name": user, "enabled": 1, "user_type": "System User"}):
		return None
	return user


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
	"""Make or update a Task for another app. Returns the task name, or None when the sync is off.

	values: Task fields to set (never name, doctype, the workflow state or the team).
	stage: the Anant stage the other app's step means (one of constants.STAGES); used only when no
	Task workflow is active.
	owner: the user to make Task Owner on a new task (the person who made the other app's record).
	note: one line for the Activity log, for example "Techo Solar: PE Approved on Work Item WI-0001".
	"""
	from anant.services import activity, team
	from anant.services.stage_map import state_field

	if app not in APPS:
		frappe.throw(_("Unknown app {0}.").format(app))
	if not sync_on(app):
		return None
	if stage and stage not in STAGES:
		frappe.throw(_("Unknown stage {0}.").format(stage))

	doc = frappe.get_doc("Task", task) if task else frappe.new_doc("Task")
	field = state_field()
	blocked = {"name", "doctype", "anant_team", "anant_stage", field or "workflow_state"}
	for key, value in (values or {}).items():
		if key not in blocked and doc.meta.has_field(key):
			doc.set(key, value)

	if doc.is_new():
		user = _usable_owner(owner)
		if user and not doc.get("anant_team"):
			doc.append(
				"anant_team",
				{"user": user, "member_role": team.OWNER, "share": 100, "joined_via": "Assigned"},
			)

	workflow = _active_workflow()
	if workflow:
		# the workflow decides the status; keep whatever the other app sent out of it
		doc.status = doc.get_db_value("status") if not doc.is_new() else "Open"
	elif stage:
		doc.status = STAGE_TASK_STATUS[stage]

	doc.flags.anant_internal = True  # Anant's own-flow path: owner and team checks are done here
	doc.flags.from_connected_app = app
	before_stage = None if doc.is_new() else doc.get_db_value("anant_stage")
	doc.save(ignore_permissions=True)

	if note and (workflow or before_stage == doc.get("anant_stage")):
		# with a workflow (or no stage change) Anant's own log line does not say what the other app did
		activity.log(doc, "Stage change", note[:500], reference=reference)
	return doc.name


def task_label(app: str) -> str:
	return _((APPS.get(app) or (None, app))[1])
