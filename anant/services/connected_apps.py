"""Other Techo apps Anant works with: Techo Solar, Techo RCC (resource_control_centre) and Techo EPS.

The Techo connected-apps convention (the same in every Techo app):
- No app imports another. Each has a `connected_apps` module, and the others look its functions up
  by name and carry on without them (`_other`).
- Each app has a switch for every other app in its settings, on by default for a new site, and a
  "Sync now" button. A link runs only while both apps allow it (`linked`).
- Installing an app later catches up on both sides: Frappe calls every app's `after_app_install`
  with the new app's name, and each app catches up the data it owns, in a background job.

What Anant does with each:
- Techo Solar makes and moves Tasks for its field records through `save_task`, and its site
  alerts show on the Task form.
- Techo RCC adds the people a submitted Final Planning books for a task to its team
  (`add_planned_people`), shows its open Issues on the Task form, and reads Anant's workload and
  task status for its planning screens (`open_tasks_by_user`, `task_summary`).
- Techo EPS builds a Share component from Anant's task team (`eps_presets`), asks who earns from
  a task (`team_members`), and its points show on the Task form and My Work (`eps_points`).
- All three send their alerts to `receive_exception_card`, which makes a ToDo and tells the people
  concerned.

Tasks written by a connected app keep Anant's rules:
- a new task always gets a Task Owner: the person who made the record, else the user the app acts as;
- with a Task workflow active, the app never moves the workflow; the step it reports is written to
  the Activity log, and people move the task with the workflow as usual;
- with no workflow, the stage moves only if Anant's own checks allow it (inspections, safety stops,
  dependencies, amendment remarks). When they don't, the other values are still saved, the stage
  stays where it is and the reason is written to the Activity log.
"""

from html import unescape

import frappe
from frappe import _
from frappe.utils import escape_html, getdate, strip_html, today

from anant.constants import CLOSED_STAGES, STAGE_TASK_STATUS, STAGES
from anant.services import activity, team
from anant.services.access import user_can_access_project
from anant.services.settings import feature_on
from anant.services.stage_map import state_field

APP = "anant"

# app -> (its switch in Anant Settings, the name people see)
CONNECTED_APPS = {
	"techo_solar": ("sync_techo_solar", "Techo Solar"),
	"resource_control_centre": ("sync_rcc", "Techo RCC"),
	"techo_eps": ("sync_techo_eps", "Techo EPS"),
}

# Task fields a connected app never writes: the team, the stage and status (moved with `stage`
# only), the workflow state, and what decides which of Anant's rules apply to the task.
KEEP_OUT = {"status", "is_template", "template_task", "depends_on", "docstatus", "name", "doctype"}

ACTIVITY_TYPE = "Connected app"


def _installed(app: str) -> bool:
	return app in frappe.get_installed_apps()


def _last(value):
	"""The value itself, or the last entry when Frappe has put it in a list."""
	if isinstance(value, list):
		return value[-1] if value else None
	return value


def registry() -> dict[str, tuple[str | None, str]]:
	"""All connected apps: built-in Techo defaults merged with any third-party app registered via
	the `anant_connected_apps` Frappe hook so Anant stays universal across industries.

	In the other app's hooks.py:
		anant_connected_apps = {"my_app": {"label": "My App", "switch": "sync_my_app"}}
	The switch (a checkbox field on Anant Settings) can be left out. Frappe puts every hook value in a
	list, one entry for each app that sets it, so the last one is read."""
	apps: dict[str, tuple[str | None, str]] = dict(CONNECTED_APPS)
	hooked = frappe.get_hooks("anant_connected_apps") or {}
	if isinstance(hooked, dict):
		for app, cfg in hooked.items():
			cfg = _last(cfg)
			if isinstance(cfg, dict):
				apps[app] = (_last(cfg.get("switch")) or None, _last(cfg.get("label")) or app)
			elif isinstance(cfg, tuple) and len(cfg) >= 2:
				apps[app] = (cfg[0], cfg[1])
			elif isinstance(cfg, str):
				apps[app] = (None, cfg)
	return apps


def sync_on(app: str) -> bool:
	"""Is task sync with this app switched on in Anant Settings (and the app installed)?"""
	entry = registry().get(app)
	if not entry or not _installed(app):
		return False
	switch = entry[0]
	return bool(feature_on(switch)) if switch else True


def _other(app: str, name: str):
	"""A function of another app's connected_apps module, or None when that app (or that version of
	it) does not have it."""
	if not _installed(app):
		return None
	try:
		return frappe.get_attr(f"{app}.connected_apps.{name}")
	except Exception:  # not in this bench (Frappe's AppNotInstalledError), or an older version without it
		frappe.clear_last_message()
		return None


def linked(app: str) -> bool:
	"""Both sides allow the link: Anant's switch for the app, and the app's own switch for Anant when
	it has one."""
	if not sync_on(app):
		return False
	theirs = _other(app, "sync_on")
	if theirs is None:
		return True
	try:
		return bool(theirs(APP))
	except Exception:
		frappe.log_error(title=f"Anant: {app}.connected_apps.sync_on failed")
		return False


def catch_up(app: str) -> dict:
	"""Anant's own side of catching up with an app. Each app catches up the data it owns, and Anant
	owns nothing another app needs copied in (RCC, Techo Solar and EPS bring their records to
	Anant), so this only reports what it found."""
	return {"app": app, "linked": linked(app)}


def last_catch_up(app: str) -> dict | None:
	"""What Anant's last catch-up with an app made. Anant copies nothing in, so always None; the other
	apps record their own (and tell the System Managers) and Anant's status table shows theirs."""
	return None


def _catch_ups(app: str) -> list[dict]:
	"""The last catch-up of the link, as the other app recorded it."""
	theirs = _other(app, "last_catch_up")
	if not theirs:
		return []
	try:
		found = theirs(APP)
	except Exception:
		frappe.log_error(title=f"Anant: reading the last catch-up from {app_label(app)} failed")
		return []
	return [found] if found else []


def on_settings_update(doc):
	"""Anant Settings saved: a link switched back on catches up what was missed while it was off."""
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return  # install and migrate run their own catch-up
	before = doc.get_doc_before_save()
	if not before:
		return
	apps = [
		app
		for app, (field, _label) in registry().items()
		if field and doc.get(field) and not before.get(field) and linked(app)
	]
	for app in apps:
		frappe.enqueue(
			"anant.services.connected_apps._run_catch_up",
			apps=[app],
			queue="long",
			enqueue_after_commit=True,
			job_id=f"anant_catch_up_switched_on_{app}",
			deduplicate=True,
		)


def _run_catch_up(apps: list[str], both_sides: bool = True):
	for app in apps:
		if not linked(app):
			continue
		catch_up(app)
		if both_sides:
			theirs = _other(app, "catch_up")
			if theirs:
				try:
					theirs(APP)
				except Exception:
					frappe.log_error(title=f"Anant: catching up with {app_label(app)} failed")


def after_app_install(app_name: str):
	"""Frappe calls this when any app is installed on the site. A connected app installed after
	Anant catches up with Anant from its own after_install; Anant catches up its side here."""
	if app_name in registry():
		frappe.enqueue(
			"anant.services.connected_apps._run_catch_up",
			apps=[app_name],
			both_sides=False,
			enqueue_after_commit=True,
			job_id=f"anant_catch_up_{app_name}",
			deduplicate=True,
		)


def catch_up_installed():
	"""After Anant is installed: catch up with every connected app already on the site (their side
	too, since their after_app_install has run before Anant's code existed)."""
	apps = [a for a in registry() if _installed(a)]
	if apps:
		frappe.enqueue(
			"anant.services.connected_apps._run_catch_up",
			apps=apps,
			enqueue_after_commit=True,
			queue="long",
			job_id="anant_catch_up_installed",
			deduplicate=True,
		)


def sync_now() -> list[str]:
	"""The Sync now button in Anant Settings: both sides of every link that is switched on."""
	apps = [a for a in registry() if linked(a)]
	if apps:
		frappe.enqueue(
			"anant.services.connected_apps._run_catch_up",
			apps=apps,
			queue="long",
			job_id="anant_catch_up_now",
			deduplicate=True,
		)
	return [app_label(a) for a in apps]


def status() -> list[dict]:
	"""For Anant Settings: each connected app, whether it is installed and whether both sides allow
	the link."""
	out = []
	for app, (switch, label) in registry().items():
		installed = _installed(app)
		out.append(
			{
				"app": app,
				"label": label,
				"switch": switch or "",
				"installed": installed,
				"anant_on": bool(feature_on(switch)) if switch else True,
				"linked": installed and linked(app),
				"catch_ups": _catch_ups(app) if installed else [],
			}
		)
	return out


def app_label(app: str) -> str:
	reg = registry()
	return reg[app][1] if app in reg else app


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
	frappe.throw(_("No active user is available to be the Task Owner."), title=_("Task Owner Required"))


def _all_or_nothing(fn, *args, **kwargs):
	"""Run a write another app asked for so that it lands whole or not at all: on any error its
	writes are rolled back before the error goes back to the caller, so a caller that logs the
	error and carries on (a catch-up) never commits half a task."""
	frappe.db.savepoint("anant_connected_write")
	try:
		return fn(*args, **kwargs)
	except Exception:
		frappe.db.rollback(save_point="anant_connected_write")
		raise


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
	return _all_or_nothing(
		_save_task, app, values, task=task, stage=stage, owner=owner, note=note, reference=reference
	)


def _save_task(
	app: str,
	values: dict,
	*,
	task: str | None = None,
	stage: str | None = None,
	owner: str | None = None,
	note: str | None = None,
	reference=None,
) -> str | None:
	if not linked(app):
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
			refused = str(e) or _("not permitted by Anant validation")
			doc = _prepare(app, values, task, owner, reference)
			doc.save(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)

	if refused:
		summary = _("{0} requested a move to {1}. The task remains at {2}: {3}").format(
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


def _hook_task_alerts(task) -> list[dict]:
	"""Universal alert providers registered by any app via `anant_task_alerts` in hooks.py."""
	out = []
	for fn_path in frappe.get_hooks("anant_task_alerts") or []:
		try:
			items = frappe.get_attr(fn_path)(task) or []
			if isinstance(items, list):
				out.extend(items)
		except Exception:
			frappe.log_error(title=f"Anant: task alert hook {fn_path} failed")
	return out


def site_alerts(task) -> list[dict]:
	"""Alerts for the Task form from any app registered via `anant_task_alerts`, plus built-in
	Techo RCC issue alerts and Techo Solar site alerts when those apps are installed and linked."""
	out = _hook_task_alerts(task) + rcc_issue_alerts(task)
	site = task.get("techo_site")
	if not site or not linked("techo_solar"):
		return out
	for doctype, filters, colour in SITE_ALERTS:
		if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
			continue
		if not frappe.get_meta(doctype).has_field("site"):
			continue
		names = frappe.get_list(
			doctype, filters={"site": site, **filters}, pluck="name", order_by="modified desc", limit=5
		)
		if names:
			out.append({"doctype": doctype, "names": names, "colour": colour, "label": _alert_label(doctype)})
	return out


# ---------------------------------------------------------------- Techo RCC

RCC = "resource_control_centre"
CLOSED_ISSUE_STATUSES = ("Resolved", "Closed")


def rcc_issue_alerts(task) -> list[dict]:
	"""Open RCC Issues whose Affected Tasks include this task."""
	if not task.get("name") or not linked(RCC) or not frappe.db.exists("DocType", "Issue Affected Task"):
		return []
	if not frappe.has_permission("Issue", "read"):
		return []
	names = frappe.get_list(
		"Issue",
		filters=[
			["Issue Affected Task", "task", "=", task.name],
			["status", "not in", list(CLOSED_ISSUE_STATUSES)],
		],
		pluck="name",
		order_by="modified desc",
		limit=5,
		distinct=True,
	)
	if not names:
		return []
	return [{"doctype": "Issue", "names": names, "colour": "yellow", "label": _("Open issues affecting this task")}]


def add_planned_people(app: str, task: str, users: list[str], reference=None) -> list[str]:
	"""Add the people a connected app has booked for a task (RCC: the employees a submitted Final
	Planning confirms) to its team. A task with no Task Owner gets the first of them as owner, the
	others join as contributors with no share. Nothing changes on a finished task, for someone
	already on the team, or for a disabled user. Returns the users added."""
	return _all_or_nothing(_add_planned_people, app, task, users, reference=reference)


def _add_planned_people(app: str, task: str, users: list[str], reference=None) -> list[str]:
	if not linked(app) or not frappe.db.exists("Task", task):
		return []
	doc = frappe.get_doc("Task", task)
	if doc.get("anant_stage") in CLOSED_STAGES or doc.get("is_template"):
		return []
	added = []
	for user in dict.fromkeys(u for u in users or [] if u):
		if user == "Guest" or not frappe.db.get_value("User", user, "enabled") or team.is_member(doc, user):
			continue
		if team.task_owner(doc):
			team.add_member(doc, user, member_role=team.HELPER, share=0, via="Planned")
		else:
			team.add_member(doc, user, member_role=team.OWNER, share=100, via="Planned")
		added.append(user)
	if not added:
		return []
	doc.flags.from_connected_app = app
	frappe.db.savepoint("anant_planned_people")
	try:
		doc.save(ignore_permissions=True)
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.db.rollback(save_point="anant_planned_people")
		frappe.clear_last_message()
		activity.log(
			frappe.get_doc("Task", task),
			ACTIVITY_TYPE,
			_("{1} planned in {0} could not be assigned to this task: {2}").format(
				app_label(app), ", ".join(added), str(e) or _("not permitted by Anant validation")
			)[:1000],
			reference=reference,
		)
		return []
	activity.log(
		doc,
		ACTIVITY_TYPE,
		_("{1} assigned to this task from the plan in {0}.").format(
			app_label(app), ", ".join(frappe.utils.get_fullname(u) for u in added)
		)[:1000],
		reference=reference,
	)
	return added


def open_tasks_by_user(users: list[str], start=None, end=None) -> dict[str, int]:
	"""How many open tasks each person is on (as owner or contributor, however they joined), for a
	connected app's staffing screens. With start and/or end, only tasks whose dates overlap them."""
	users = [u for u in users or [] if u]
	if not users:
		return {}
	rows = frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task", "user": ["in", users]}, fields=["parent", "user"]
	)
	if not rows:
		return dict.fromkeys(users, 0)
	filters = {
		"name": ["in", list({r.parent for r in rows})],
		"anant_stage": ["not in", list(CLOSED_STAGES)],
		"status": ["not in", ["Completed", "Cancelled"]],
		"is_template": 0,
	}
	open_tasks = {}
	for t in frappe.get_all("Task", filters=filters, fields=["name", "exp_start_date", "exp_end_date"]):
		if start and t.exp_end_date and getdate(t.exp_end_date) < getdate(start):
			continue
		if end and t.exp_start_date and getdate(t.exp_start_date) > getdate(end):
			continue
		open_tasks[t.name] = t
	counts = dict.fromkeys(users, 0)
	for r in rows:
		if r.parent in open_tasks:
			counts[r.user] += 1
	return counts


def task_summary(tasks: list[str]) -> dict[str, dict]:
	"""Stage, workflow state, Task Owner and lateness of each task, for a connected app's screens.
	Only tasks the person may read."""
	tasks = [t for t in tasks or [] if t]
	if not tasks:
		return {}
	wf_field = state_field()
	fields = ["name", "anant_stage", "exp_end_date", "status"] + ([wf_field] if wf_field else [])
	rows = frappe.get_list("Task", filters={"name": ["in", tasks]}, fields=fields)
	# the Task Owner is the team row with the Owner role
	owner_of = dict(
		frappe.get_all(
			"Anant Task Member",
			filters={"parenttype": "Task", "parent": ["in", [t.name for t in rows] or [""]], "member_role": team.OWNER},
			fields=["parent", "user"],
			as_list=True,
		)
	)
	out = {}
	for t in rows:
		owner = owner_of.get(t.name)
		closed = t.anant_stage in CLOSED_STAGES or t.status in ("Completed", "Cancelled")
		late = bool(t.exp_end_date and getdate(t.exp_end_date) < getdate(today()) and not closed)
		out[t.name] = {
			"stage": _(t.anant_stage or ""),
			"state": _(t.get(wf_field) or "") if wf_field else "",
			"owner": owner,
			"owner_name": frappe.utils.get_fullname(owner) if owner else "",
			"late": late,
			"days_late": (getdate(today()) - getdate(t.exp_end_date)).days if late else 0,
		}
	return out


# ---------------------------------------------------------------- Techo EPS

EPS = "techo_eps"


def eps_presets() -> list[dict]:
	"""What Techo EPS may build ready-made components from: the task team's shares of work. EPS
	makes each one once, if missing, and an EPS administrator adds it to a structure."""
	return [
		{
			"name": _("Anant task team"),
			"abbr": "ANANT_TEAM",
			"eps_type": "Share",
			"document_type": "Task",
			"share_table": "anant_team",
			"share_column": "share",
			"description": _(
				"Distributes the points of a task by the work shares of its assigned users (Users tab). Shares always total 100%."
			),
		}
	]


def team_members(task: str) -> list[str]:
	"""Everyone who earns from a task: its current Anant team. Techo EPS uses it so nobody approves
	a task they earn from."""
	if not frappe.db.exists("Task", task):
		return []
	return frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task", "parent": task}, pluck="user", order_by="idx asc"
	)


def eps_points(task=None, users: list[str] | None = None, from_date=None, to_date=None) -> dict | None:
	"""Points from Techo EPS for the Task form (task) or My Work (users and a period), or None when
	the link is off or EPS cannot say."""
	if not linked(EPS):
		return None
	try:
		if task is not None:
			fn = _other(EPS, "task_points")
			return fn(task.name if hasattr(task, "name") else task) if fn else None
		fn = _other(EPS, "points_by_user")
		return fn(users or [], from_date, to_date) if fn else None
	except Exception:
		frappe.log_error(title="Anant: reading points from Techo EPS failed")
		return None


# ---------------------------------------------------------------- alerts from connected apps

# severity of a card -> priority of its ToDo
CARD_PRIORITY = {"RED": "High", "CRITICAL": "High", "HIGH": "High", "INFO": "Low", "LOW": "Low"}
PRIORITIES = ("Low", "Medium", "High")


def receive_exception_card(card: dict | str) -> dict:
	"""An alert from a connected app ("exception card", schema 1.0), about one of its records.

	A record has one open ToDo for each category of alert. The same alert again changes nothing; one
	with other words is added to that ToDo, so nothing the app reports is lost. Everyone concerned is
	notified and the Activity log says so. With the link to the app off, only the ToDo is made: the
	apps count a card as delivered once Anant has it, so refusing it would lose the alert.

	Not whitelisted: only other apps on the site call it."""
	return _all_or_nothing(_receive_card, frappe._dict(frappe.parse_json(card) or {}))


def _receive_card(card) -> dict:
	app = _text(card.source_app)
	doctype, name = _text(card.source_doctype), _text(card.source_name)
	exists = bool(
		doctype and name and frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, name)
	)
	project, company = _text(card.project) or None, _text(card.company) or None
	category = _text(card.category, 140) or _("Alert")
	headline = _text(card.headline, 300) or category
	details = _text(card.details, 2000)
	priority = CARD_PRIORITY.get(_text(card.severity).upper(), "Medium")
	label = app_label(app) if app else _("Connected app")

	people = _card_people(card, doctype if exists else None, name, project, company)
	# Assigned To on a task puts people on its team, and nobody reviews a task they are on. So an
	# alert about a task names the task in its text and is not assigned on it.
	on_record = exists and doctype != "Task"
	source = "" if on_record else " ".join(filter(None, (label, _(doctype) if doctype else "", name)))
	todo, change = _card_todo(
		(doctype, name) if on_record else None, people[0], priority, f"[{category}]", source, headline, details
	)

	told = []
	if change and (app not in registry() or linked(app)):
		told = people
		task = name if exists and doctype == "Task" else frappe._dict(name=None, project=project, company=company)
		activity.log(
			task,
			ACTIVITY_TYPE,
			_("{0}: {1}").format(label, headline)[:1000],
			reference=frappe._dict(doctype=doctype, name=name) if exists else None,
		)
		activity.notify(
			people,
			escape_html(_("{0}: {1}").format(label, headline)[:140]),
			doctype=doctype if exists else "ToDo",
			name=name if exists else todo,
			message=_card_html(f"[{category}]", source, headline, details),
		)
	return {"accepted": True, "todo": todo, "deduped": not change, "notified": told, "reference_linked": exists}


def _text(value, limit: int = 140) -> str:
	return str(value or "").strip()[:limit]


def _card_html(*lines) -> str:
	"""The words can come from a supplier's or customer's login, so they are always escaped."""
	return "".join(f"<p>{escape_html(line)}</p>" for line in lines if line)


def _plain(text: str) -> str:
	return " ".join(unescape(strip_html(text or "")).split())


def _card_people(card, doctype: str | None, name: str, project: str | None, company: str | None) -> list[str]:
	"""Who an alert is for: the person the app names, else everyone with one of its roles who has access
	to the project and company. The ToDo goes to the first, so those who may open the record come first.
	Never the person whose action raised it by default: that can be a supplier's login."""
	named = _text(card.assigned_user)
	roles = [r for r in card.assigned_roles or [] if r]
	names = (
		frappe.get_all("Has Role", {"role": ["in", roles], "parenttype": "User"}, pluck="parent", distinct=True)
		if roles
		else []
	)
	users = frappe.get_all(
		"User",
		{"name": ["in", [named, *names]], "enabled": 1, "user_type": "System User"},
		pluck="name",
		order_by="name asc",
	)
	if named in users:
		return [named]
	users = [u for u in users if u != "Administrator" and user_can_access_project(u, project, company)]
	if doctype:
		users.sort(key=lambda u: not frappe.has_permission(doctype, "read", doc=name, user=u))
	return users or ["Administrator"]


def _card_todo(record, user: str, priority: str, *lines) -> tuple[str, bool]:
	"""The open ToDo of this record and category, made or added to: its name, and whether anything in it
	is new."""
	tag, source, *news = lines
	filters = {"status": "Open"}
	if record:
		filters.update(reference_type=record[0], reference_name=record[1])
	else:
		filters.update(reference_type=["is", "not set"], allocated_to=user)
	for row in frappe.get_all("ToDo", filters, ["name", "description", "priority"], order_by="creation asc"):
		text = _plain(row.description)
		if not text.startswith(_plain(escape_html(tag))) or _plain(escape_html(source)) not in text:
			continue
		higher = PRIORITIES.index(priority) > PRIORITIES.index(row.priority or "Medium")
		known = _plain(_card_html(*news)) in text
		if known and not higher:
			return row.name, False
		todo = frappe.get_doc("ToDo", row.name)
		if not known:
			todo.description += _card_html(*news)
		if higher:
			todo.priority = priority
		todo.save(ignore_permissions=True)
		return todo.name, True
	todo = frappe.new_doc("ToDo")
	todo.update({"allocated_to": user, "priority": priority, "description": _card_html(*lines)})
	if record:
		todo.reference_type, todo.reference_name = record
	todo.insert(ignore_permissions=True)
	return todo.name, True
