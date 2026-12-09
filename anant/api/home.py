"""Home screens: boot info, My Work, Team Board and Reports."""

import frappe
from frappe import _
from frappe.utils import add_days, getdate, today

from anant.constants import (
	CLOSED_STAGES,
	DUTIES,
	DUTY_DECIDE,
	DUTY_MANAGE_QUALITY,
	DUTY_MANAGE_SAFETY,
	DUTY_REPORTS,
	DUTY_SETUP,
	DUTY_WORK,
	FEATURES,
	STAGES,
	TASK_STATUS_STAGE,
)
from anant.services import requests as req_service
from anant.services import workflows
from anant.services.common import full_name
from anant.services.duties import (
	get_user_duties,
	home_page,
	require_duty,
	user_can_access_project,
	visible_companies,
	visible_projects,
)

BASE_TASK_FIELDS = [
	"name",
	"subject",
	"project",
	"status",
	"anant_stage",
	"exp_end_date",
	"priority",
	"progress",
	"modified",
]


def _task_fields() -> list[str]:
	"""Task columns to read. The workflow state column only exists when a workflow made it."""
	fields = list(BASE_TASK_FIELDS)
	state = workflows.state_field()
	if state:
		fields.append(f"{state} as workflow_state")
	return fields


def _with_stage(tasks):
	"""Tasks made before Anant was installed have no stage yet: work it out from their status."""
	for t in tasks:
		if not t.anant_stage:
			t.anant_stage = TASK_STATUS_STAGE.get(t.status or "Open", STAGES[0])
		t.setdefault("workflow_state", None)
	return tasks


def can_open_anant() -> bool:
	return bool(get_user_duties())


def boot_session(bootinfo):
	if frappe.session.user == "Guest":
		return
	try:
		settings = frappe.get_cached_doc("Anant Settings")
	except Exception:
		return
	bootinfo.anant = {
		"duties": get_user_duties(),
		"home": home_page(),
		"setup_complete": bool(settings.setup_complete),
		"features": {k: bool(settings.get(k)) for k in FEATURES},
	}


@frappe.whitelist(methods=["GET"])
def whoami():
	settings = frappe.get_cached_doc("Anant Settings")
	return {
		"duties": get_user_duties(),
		"home": home_page(),
		"setup_complete": bool(settings.setup_complete),
		"features": {k: bool(settings.get(k)) for k in FEATURES},
		"all_duties": DUTIES,
	}


def _my_tasks(user):
	names = frappe.get_all(
		"Anant Task Member",
		filters={"parenttype": "Task", "user": user},
		fields=["parent", "member_role", "share"],
	)
	if not names:
		return []
	role_of = {n.parent: n for n in names}
	tasks = frappe.get_all(
		"Task",
		filters={"name": ["in", list(role_of)]},
		fields=_task_fields(),
		order_by="exp_end_date asc",
		limit=500,
	)
	_with_stage(tasks)
	actions = workflows.transitions_for_many(tasks, user)
	for t in tasks:
		t.transitions = actions.get(t.name, [])
		t.my_role = role_of[t.name].member_role
		t.my_share = role_of[t.name].share
		t.overdue = bool(
			t.exp_end_date
			and getdate(t.exp_end_date) < getdate(today())
			and t.anant_stage not in CLOSED_STAGES
		)
	return tasks


@frappe.whitelist(methods=["GET"])
def my_work():
	require_duty(DUTY_WORK)
	user = frappe.session.user
	tasks = _my_tasks(user)
	by_stage = {s: [] for s in STAGES}
	for t in tasks:
		by_stage.setdefault(t.anant_stage or STAGES[0], []).append(t)
	waiting = req_service.pending_for(user)
	# work sent back to me
	for t in tasks:
		if t.anant_stage == "Changes needed" and t.my_role == "Owner":
			notes = frappe.db.get_value(
				"Anant Review Round",
				{"task": t.name, "status": "Sent back"},
				"decision_notes",
				order_by="round_no desc",
			)
			waiting.append(
				{
					"kind": "changes",
					"task": t.name,
					"task_subject": t.subject,
					"title": _("Changes needed on {0}").format(t.subject),
					"reason": notes,
				}
			)
	mine = {
		"extensions": frappe.get_all(
			"Anant Deadline Extension",
			filters={"requested_by": user, "status": "Waiting for approval"},
			fields=["name", "task", "task_subject", "new_end_date", "extra_days", "current_step"],
		),
		"handovers": frappe.get_all(
			"Anant Handover",
			filters={"from_user": user, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
			fields=["name", "task", "task_subject", "to_user", "status", "handover_type"],
		),
		"help": frappe.get_all(
			"Anant Collaboration Request",
			filters={"requested_by": user, "status": ["in", ["Waiting for approval", "Waiting for answer"]]},
			fields=["name", "task", "task_subject", "ask_user", "share_offered", "status"],
		),
	}
	for h in mine["handovers"]:
		h.to_name = full_name(h.to_user)
	for h in mine["help"]:
		h.to_name = full_name(h.ask_user)
	open_count = len([t for t in tasks if t.anant_stage not in CLOSED_STAGES])
	return {
		"first_name": (frappe.db.get_value("User", user, "first_name") or ""),
		"by_stage": by_stage,
		"waiting": waiting,
		"mine": mine,
		"counts": {
			"open": open_count,
			"overdue": len([t for t in tasks if t.overdue]),
			"due_this_week": len(
				[
					t
					for t in tasks
					if t.exp_end_date
					and t.anant_stage not in CLOSED_STAGES
					and getdate(today()) <= getdate(t.exp_end_date) <= getdate(add_days(today(), 7))
				]
			),
			"in_review": len(by_stage.get("In review", [])),
		},
	}


def _visible_projects(user):
	return visible_projects(user)


def _visible_companies(user):
	return visible_companies(user)


def _team_tasks(project=None, person=None, with_actions=False):
	user = frappe.session.user
	filters = {"status": ["!=", "Cancelled"], "is_template": 0}
	projects = _visible_projects(user)
	companies = _visible_companies(user)
	if project:
		if not user_can_access_project(user, project):
			frappe.throw(_("You cannot see project {0}.").format(project), frappe.PermissionError)
		filters["project"] = project
	elif projects is not None:
		filters["project"] = ["in", projects]
	if companies is not None:
		filters["company"] = ["in", companies]
	if person:
		names = frappe.get_all(
			"Anant Task Member", filters={"parenttype": "Task", "user": person}, pluck="parent"
		)
		filters["name"] = ["in", names or [""]]
	tasks = frappe.get_all(
		"Task", filters=filters, fields=_task_fields(), order_by="exp_end_date asc", limit=1000
	)
	tasks = [t for t in _with_stage(tasks) if t.anant_stage != "Cancelled"]
	if with_actions:
		actions = workflows.transitions_for_many(tasks, user)
		for t in tasks:
			t.transitions = actions.get(t.name, [])
	members = frappe.get_all(
		"Anant Task Member",
		filters={"parenttype": "Task", "parent": ["in", [t.name for t in tasks] or [""]]},
		fields=["parent", "user", "member_role", "share"],
	)
	team = {}
	for m in members:
		team.setdefault(m.parent, []).append(m)
	for t in tasks:
		t.team = team.get(t.name, [])
		owner = next((m.user for m in t.team if m.member_role == "Owner"), None)
		t.owner_user = owner
		t.owner_name = full_name(owner)
		t.overdue = bool(
			t.exp_end_date
			and getdate(t.exp_end_date) < getdate(today())
			and t.anant_stage not in CLOSED_STAGES
		)
	return tasks


@frappe.whitelist(methods=["GET"])
def team_board(project: str | None = None, person: str | None = None):
	require_duty(DUTY_DECIDE)
	tasks = _team_tasks(project, person, with_actions=True)
	by_stage = {s: [] for s in STAGES if s != "Cancelled"}
	for t in tasks:
		by_stage.setdefault(t.anant_stage or STAGES[0], []).append(t)
	workload = {}
	for t in tasks:
		if t.anant_stage in CLOSED_STAGES:
			continue
		for m in t.team:
			w = workload.setdefault(
				m.user, {"user": m.user, "name": full_name(m.user), "open": 0, "overdue": 0}
			)
			w["open"] += 1
			if t.overdue:
				w["overdue"] += 1
	from anant.services.reviews import queue

	decisions = [r for r in queue() if r.status == "Recommended"]
	approvals = req_service.approvals_for()
	projects = _visible_projects(frappe.session.user)
	companies = _visible_companies(frappe.session.user)
	project_filters = {"status": "Open"}
	if projects is not None:
		project_filters["name"] = ["in", projects]
	if companies is not None:
		project_filters["company"] = ["in", companies]
	return {
		"by_stage": by_stage,
		"overdue": [t for t in tasks if t.overdue],
		"workload": sorted(workload.values(), key=lambda w: -w["open"]),
		"decisions": decisions,
		"approvals": approvals,
		"projects": frappe.get_all(
			"Project", filters=project_filters, fields=["name", "project_name"], limit=200
		),
		"counts": {
			"open": len([t for t in tasks if t.anant_stage not in CLOSED_STAGES]),
			"overdue": len([t for t in tasks if t.overdue]),
			"in_review": len(by_stage.get("In review", [])),
			"waiting": len(decisions) + len([a for a in approvals if a.get("actionable")]),
		},
	}


@frappe.whitelist(methods=["GET"])
def reports(project: str | None = None, from_date: str | None = None, to_date: str | None = None):
	require_duty(DUTY_REPORTS, DUTY_DECIDE, DUTY_SETUP, DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY)
	tasks = _team_tasks(project)
	stage_counts = {s: 0 for s in STAGES}
	for t in tasks:
		stage_counts[t.anant_stage or STAGES[0]] = stage_counts.get(t.anant_stage or STAGES[0], 0) + 1
	names = [t.name for t in tasks] or [""]
	rounds = frappe.get_all(
		"Anant Review Round",
		filters={"task": ["in", names]},
		fields=["task", {"MAX": "round_no", "as": "rounds"}],
		group_by="task",
	)
	round_hist = {}
	for r in rounds:
		round_hist[r.rounds] = round_hist.get(r.rounds, 0) + 1
	checks = {}
	for kind, doctype in (("Quality", "Anant Quality Check"), ("Safety", "Anant Safety Check")):
		rows = frappe.get_all(
			doctype,
			filters={"task": ["in", names], "status": ["in", ["Passed", "Failed", "Re-checked"]]},
			fields=["status", {"COUNT": "*", "as": "n"}],
			group_by="status",
		)
		checks[kind] = {r.status: r.n for r in rows}
	by_project = {}
	for t in tasks:
		p = by_project.setdefault(
			t.project or _("No project"),
			{"project": t.project or _("No project"), "open": 0, "done": 0, "overdue": 0},
		)
		if t.anant_stage == "Done":
			p["done"] += 1
		elif t.anant_stage not in CLOSED_STAGES:
			p["open"] += 1
		if t.overdue:
			p["overdue"] += 1
	delays = sorted([t for t in tasks if t.overdue], key=lambda t: str(t.exp_end_date))[:50]
	for t in delays:
		t.days_late = (getdate(today()) - getdate(t.exp_end_date)).days
	return {
		"stage_counts": stage_counts,
		"review_rounds": [{"rounds": k, "tasks": v} for k, v in sorted(round_hist.items())],
		"checks": checks,
		"by_project": sorted(by_project.values(), key=lambda p: -p["open"]),
		"delays": delays,
		"total": len(tasks),
	}


@frappe.whitelist(methods=["GET"])
def can_access(user: str, project: str | None = None) -> bool:
	require_duty(DUTY_DECIDE, DUTY_SETUP)
	return user_can_access_project(user, project)
