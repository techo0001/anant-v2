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
	"creation",
	"company",
	"anant_rework_count",
]


def _task_fields() -> list[str]:
	"""Task columns to read. The workflow state column only exists when a workflow made it."""
	fields = list(BASE_TASK_FIELDS)
	state = workflows.state_field()
	if state:
		fields.append(f"{state} as workflow_state")
	return fields


def _with_stage(tasks):
	"""Tasks made before Anant was installed have no stage yet: work it out from their status.
	Every task also gets its state as people see it (the workflow's own state name)."""
	closed = workflows.closed_state_names()
	for t in tasks:
		if not t.anant_stage:
			t.anant_stage = TASK_STATUS_STAGE.get(t.status or "Open", STAGES[0])
		t.setdefault("workflow_state", None)
		t.display_state = workflows.task_display_state(t)
		t.is_closed = t.display_state in closed or t.anant_stage in CLOSED_STAGES
	return tasks


def _by_state(tasks, states, skip_cancelled=False) -> dict:
	"""Tasks grouped by state, in workflow order. A task in a state the workflow no longer has is
	still listed, under its own state, so no task disappears."""
	out = {m["name"]: [] for m in states if not (skip_cancelled and m["is_cancelled"])}
	for t in tasks:
		out.setdefault(t.display_state or "", []).append(t)
	return out


def _count_states(tasks, states, test) -> int:
	names = {m["name"] for m in states if test(m)}
	return len([t for t in tasks if t.display_state in names])


def _with_blockers(tasks):
	"""Each task's ERPNext "Depends on" links: the unfinished tasks it waits for (blocked_by), and
	the unfinished tasks that wait for it (needed_by)."""
	from anant.events.task import dependency_links

	links = dependency_links([t.name for t in tasks])
	for t in tasks:
		mine = links.get(t.name) or {}
		t.blocked_by = [d for d in mine.get("waits_for", []) if not d["done"]]
		t.needed_by = [d for d in mine.get("needed_by", []) if not d["done"]]
	return tasks


def _delegation_info(user):
	from anant.services.duties import delegations_to

	day = today()
	away = frappe.get_all(
		"Anant Delegation",
		filters={"from_user": user, "active": 1, "to_date": [">=", day]},
		fields=["name", "to_user", "from_date", "to_date", "company"],
		order_by="from_date desc",
	)
	for a in away:
		a.to_name = full_name(a.to_user)
	acting = [{"user": r.from_user, "name": full_name(r.from_user), "company": r.company} for r in delegations_to(user)]
	return {"away": away, "acting_for": acting}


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


# Open tasks are listed in full (up to a high limit); finished ones only the most recent. A
# person's or team's history of closed tasks must never push their open work off the list (audit
# F-17).
OPEN_LIMIT = 2000
RECENT_CLOSED = 200
REPORT_LIMIT = 20000


def _open_and_recent(filters: dict, open_limit: int, closed_limit: int) -> list:
	done = list(CLOSED_STAGES)
	open_tasks = frappe.get_all(
		"Task",
		filters={**filters, "anant_stage": ["not in", done], "status": ["not in", ["Completed", "Cancelled"]]},
		fields=_task_fields(),
		order_by="creation desc",  # every Anant list shows the newest first
		limit=open_limit,
	)
	seen = {t.name for t in open_tasks}
	closed = frappe.get_all(
		"Task",
		filters=filters,
		or_filters=[["anant_stage", "in", done], ["status", "in", ["Completed", "Cancelled"]]],
		fields=_task_fields(),
		order_by="modified desc",
		limit=closed_limit,
	)
	tasks = open_tasks + [t for t in closed if t.name not in seen]
	tasks.sort(key=lambda t: str(t.get("creation") or ""), reverse=True)
	return tasks


def _my_tasks(user):
	names = frappe.get_all(
		"Anant Task Member",
		filters={"parenttype": "Task", "user": user},
		fields=["parent", "member_role", "share"],
	)
	if not names:
		return []
	role_of = {n.parent: n for n in names}
	tasks = _open_and_recent(
		{"name": ["in", list(role_of)]}, open_limit=OPEN_LIMIT, closed_limit=RECENT_CLOSED
	)
	_with_stage(tasks)
	_with_blockers(tasks)
	actions = workflows.transitions_for_many(tasks, user)
	for t in tasks:
		t.transitions = actions.get(t.name, [])
		t.my_role = role_of[t.name].member_role
		t.my_share = role_of[t.name].share
		t.overdue = bool(t.exp_end_date and getdate(t.exp_end_date) < getdate(today()) and not t.is_closed)
	return tasks


@frappe.whitelist(methods=["GET"])
def my_work():
	require_duty(DUTY_WORK)
	user = frappe.session.user
	tasks = _my_tasks(user)
	by_stage = {s: [] for s in STAGES}
	for t in tasks:
		by_stage.setdefault(t.anant_stage or STAGES[0], []).append(t)
	states = workflows.states_meta()
	by_state = _by_state(tasks, states)
	waiting = req_service.pending_for(user)
	# work sent back to me, and changes a reviewer at an earlier level asked for
	from anant.services import levels

	for t in tasks:
		if t.my_role != "Owner" or t.anant_stage not in ("Changes needed", "In review"):
			continue
		fb = levels.feedback(t)
		if t.anant_stage == "Changes needed":
			notes = (fb or {}).get("notes") or frappe.db.get_value(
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
					"by_name": (fb or {}).get("by_name"),
					"level_label": (fb or {}).get("level_label"),
				}
			)
		elif fb and fb["open"] and fb["outcome"] == "Recommended changes":
			waiting.append(
				{
					"kind": "changes",
					"task": t.name,
					"task_subject": t.subject,
					"title": _("{0} asked for changes on {1}").format(fb["level_label"] or _("A reviewer"), t.subject),
					"reason": fb["notes"],
					"by_name": fb["by_name"],
					"level_label": fb["level_label"],
					"note": _("The review goes on to the next approver, who decides. You can start on the changes now."),
				}
			)
	mine = {
		"extensions": frappe.get_all(
			"Anant Deadline Extension",
			filters={"requested_by": user, "status": "Waiting for approval"},
			fields=["name", "task", "task_subject", "new_end_date", "extra_days", "current_step"],
			order_by="creation desc",
		),
		"handovers": frappe.get_all(
			"Anant Handover",
			filters={"from_user": user, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
			fields=["name", "task", "task_subject", "to_user", "status", "handover_type"],
			order_by="creation desc",
		),
		"help": frappe.get_all(
			"Anant Collaboration Request",
			filters={"requested_by": user, "status": ["in", ["Waiting for approval", "Waiting for answer"]]},
			fields=["name", "task", "task_subject", "ask_user", "share_offered", "status"],
			order_by="creation desc",
		),
	}
	for h in mine["handovers"]:
		h.to_name = full_name(h.to_user)
	for h in mine["help"]:
		h.to_name = full_name(h.ask_user)
	open_count = len([t for t in tasks if not t.is_closed])
	return {
		"delegation": _delegation_info(user),
		"first_name": (frappe.db.get_value("User", user, "first_name") or ""),
		"states": states,
		"by_state": by_state,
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
					and not t.is_closed
					and getdate(today()) <= getdate(t.exp_end_date) <= getdate(add_days(today(), 7))
				]
			),
			"in_review": _count_states(tasks, states, lambda m: m["open_review"] or m["checks_must_pass"]),
		},
	}


def _visible_projects(user):
	return visible_projects(user)


def _visible_companies(user):
	return visible_companies(user)


def _team_tasks(project=None, person=None, with_actions=False, extra_filters=None, whole_period=False):
	"""Tasks for Team Board (open ones, and the most recent finished ones) or, with whole_period,
	for Reports: every task in the period, finished or not."""
	user = frappe.session.user
	filters = {"status": ["!=", "Cancelled"], "is_template": 0, **(extra_filters or {})}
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
	if whole_period:
		tasks = frappe.get_all("Task", filters=filters, fields=_task_fields(), order_by="creation desc", limit=REPORT_LIMIT)
	else:
		tasks = _open_and_recent(filters, open_limit=OPEN_LIMIT, closed_limit=RECENT_CLOSED)
	cancelled = workflows.cancelled_state_names()
	tasks = [t for t in _with_stage(tasks) if t.anant_stage != "Cancelled" and t.display_state not in cancelled]
	if with_actions:
		_with_blockers(tasks)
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
		t.overdue = bool(t.exp_end_date and getdate(t.exp_end_date) < getdate(today()) and not t.is_closed)
	return tasks


@frappe.whitelist(methods=["GET"])
def team_board(project: str | None = None, person: str | None = None):
	require_duty(DUTY_DECIDE)
	tasks = _team_tasks(project, person, with_actions=True)
	by_stage = {s: [] for s in STAGES if s != "Cancelled"}
	for t in tasks:
		by_stage.setdefault(t.anant_stage or STAGES[0], []).append(t)
	states = workflows.states_meta()
	by_state = _by_state(tasks, states, skip_cancelled=True)
	workload = {}
	for t in tasks:
		if t.is_closed:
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
		"delegation": _delegation_info(frappe.session.user),
		"states": states,
		"by_state": by_state,
		"by_stage": by_stage,
		"overdue": [t for t in tasks if t.overdue],
		"workload": sorted(workload.values(), key=lambda w: -w["open"]),
		"decisions": decisions,
		"approvals": approvals,
		"projects": frappe.get_all(
			"Project", filters=project_filters, fields=["name", "project_name"], limit=200
		),
		"counts": {
			"open": len([t for t in tasks if not t.is_closed]),
			"overdue": len([t for t in tasks if t.overdue]),
			"in_review": _count_states(tasks, states, lambda m: m["open_review"] or m["checks_must_pass"]),
			"waiting": len(decisions) + len([a for a in approvals if a.get("actionable")]),
		},
	}


@frappe.whitelist(methods=["POST"])
def export_report(rows: str | list, fmt: str = "xlsx"):
	"""The Reports screen as an Excel or PDF file. rows are the tables on screen, one list per line
	(empty lines between tables), as the screen's CSV download builds them."""
	import html

	from frappe.utils import cstr, today

	require_duty(DUTY_REPORTS, DUTY_DECIDE, DUTY_SETUP, DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY)
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	if not isinstance(rows, list) or len(rows) > 20000:
		frappe.throw(_("Nothing to download."))
	rows = [[cstr(c)[:2000] if not isinstance(c, (int, float)) else c for c in (r or [])][:50] for r in rows]
	name = f"anant-report-{today()}"
	if fmt == "xlsx":
		from frappe.utils.xlsxutils import make_xlsx

		safe = [[("'" + c) if isinstance(c, str) and c[:1] in ("=", "+", "-", "@") else c for c in r] for r in rows]
		frappe.response["filename"] = f"{name}.xlsx"
		frappe.response["filecontent"] = make_xlsx(safe, "Anant report").getvalue()
		frappe.response["type"] = "binary"
		return
	if fmt != "pdf":
		frappe.throw(_("Pick CSV, Excel or PDF."))
	from frappe.utils.pdf import get_pdf

	parts, table = [], []

	def flush():
		if not table:
			return
		head, *body = table
		parts.append(
			"<table><thead><tr>"
			+ "".join(f"<th>{html.escape(cstr(c))}</th>" for c in head)
			+ "</tr></thead><tbody>"
			+ "".join("<tr>" + "".join(f"<td>{html.escape(cstr(c))}</td>" for c in r) + "</tr>" for r in body)
			+ "</tbody></table>"
		)
		table.clear()

	title, *rest = rows or [[]]
	for r in rest:
		if not r:
			flush()
		else:
			table.append(r)
	flush()
	doc = f"""<html><head><meta charset="utf-8"><style>
		body {{ font-family: sans-serif; font-size: 10px; }}
		h1 {{ font-size: 16px; margin: 0 0 4px; }} .sub {{ color: #666; margin-bottom: 12px; }}
		table {{ width: 100%; border-collapse: collapse; margin-bottom: 14px; page-break-inside: auto; }}
		th, td {{ border: 1px solid #ddd; padding: 4px 6px; text-align: left; }} th {{ background: #f3f3f3; }}
		tr {{ page-break-inside: avoid; }}
	</style></head><body><h1>{html.escape(cstr(title[0] if title else _("Anant report")))}</h1>
	<div class="sub">{html.escape(" · ".join(cstr(c) for c in title[1:] if cstr(c)))}</div>{"".join(parts)}</body></html>"""
	frappe.local.response.filename = f"{name}.pdf"
	frappe.local.response.filecontent = get_pdf(doc, {"orientation": "Landscape"})
	frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["GET"])
def reports(project: str | None = None, from_date: str | None = None, to_date: str | None = None):
	"""Management reports. With dates, a task counts when it was made before the end date and
	something happened on it (it changed) on or after the start date."""
	require_duty(DUTY_REPORTS, DUTY_DECIDE, DUTY_SETUP, DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY)
	# dates are part of the query, so the 1000-task limit applies to the tasks in the period
	dates = {}
	if from_date:
		dates["modified"] = [">=", f"{getdate(from_date)} 00:00:00"]
	if to_date:
		dates["creation"] = ["<=", f"{getdate(to_date)} 23:59:59.999999"]
	tasks = _team_tasks(project, extra_filters=dates, whole_period=True)
	stage_counts = {s: 0 for s in STAGES}
	for t in tasks:
		stage_counts[t.anant_stage or STAGES[0]] = stage_counts.get(t.anant_stage or STAGES[0], 0) + 1
	states = workflows.states_meta()
	state_counts = {m["name"]: 0 for m in states}
	for t in tasks:
		state_counts[t.display_state] = state_counts.get(t.display_state, 0) + 1
	names = [t.name for t in tasks] or [""]
	rounds = frappe.get_all(
		"Anant Review Round",
		filters={"task": ["in", names]},
		fields=["task", "round_no", "status", "decision"],
		order_by="task asc, round_no asc",
	)
	by_task_rounds: dict = {}
	for r in rounds:
		by_task_rounds.setdefault(r.task, []).append(r)
	round_hist = {}
	for task_rounds in by_task_rounds.values():
		top = max(r.round_no for r in task_rounds)
		round_hist[top] = round_hist.get(top, 0) + 1
	checks = {}
	first_checks = {"total": 0, "passed": 0}
	first_by_task: dict = {}
	failing_points: dict = {}
	check_names: dict = {}
	for kind, doctype in (("Quality", "Anant Quality Inspection"), ("Safety", "Anant Safety Inspection")):
		rows = frappe.get_all(
			doctype,
			filters={"task": ["in", names], "status": ["in", ["Passed", "Failed", "Re-inspected", "Waived", "Postponed"]]},
			fields=["name", "task", "status", "recheck_of"],
		)
		counts = {}
		for r in rows:
			counts[r.status] = counts.get(r.status, 0) + 1
			if not r.recheck_of and r.status in ("Passed", "Failed", "Re-inspected"):
				first_checks["total"] += 1
				first_checks["passed"] += 1 if r.status == "Passed" else 0
				mine = first_by_task.setdefault(r.task, [0, 0])  # [first inspections, passed]
				mine[0] += 1
				mine[1] += 1 if r.status == "Passed" else 0
		checks[kind] = counts
		check_names[doctype] = [r.name for r in rows]
	for doctype, parents in check_names.items():
		if not parents:
			continue
		for r in frappe.get_all(
			"Anant Inspection Reading",
			filters={"parenttype": doctype, "parent": ["in", parents], "result": "Fail"},
			fields=["check_point"],
		):
			failing_points[r.check_point] = failing_points.get(r.check_point, 0) + 1
	by_project = {}
	for t in tasks:
		p = by_project.setdefault(
			t.project or _("No project"),
			{"project": t.project or _("No project"), "open": 0, "done": 0, "overdue": 0, "reworks": 0, "rounds": 0, "reviewed": 0},
		)
		if t.is_closed:
			p["done"] += 1
		else:
			p["open"] += 1
		if t.overdue:
			p["overdue"] += 1
		p["reworks"] += int(t.anant_rework_count or 0)
		task_rounds = by_task_rounds.get(t.name)
		if task_rounds:
			p["reviewed"] += 1
			p["rounds"] += max(r.round_no for r in task_rounds)
	for p in by_project.values():
		p["avg_rounds"] = round(p["rounds"] / p["reviewed"], 2) if p["reviewed"] else 0
	# first-pass yield: reviewed tasks approved on their first round, never sent back
	reviewed = [
		t for t in tasks if any(r.decision == "Approved" for r in by_task_rounds.get(t.name, []))
	]
	first_pass = [
		t
		for t in reviewed
		if not int(t.anant_rework_count or 0)
		and not any(r.decision == "Sent back" for r in by_task_rounds.get(t.name, []))
	]
	delays = sorted([t for t in tasks if t.overdue], key=lambda t: str(t.get("creation") or ""), reverse=True)[:50]
	for t in delays:
		t.days_late = (getdate(today()) - getdate(t.exp_end_date)).days
	# one row per task, tagged with what each number card counts, so clicking a card lists them
	done_states = {m["name"] for m in states if m["is_closed"] and not m["is_cancelled"]}
	reviewed_names, first_pass_names = {t.name for t in reviewed}, {t.name for t in first_pass}
	task_rows = []
	for t in sorted(tasks, key=lambda t: str(t.get("creation") or ""), reverse=True):
		first = first_by_task.get(t.name)
		task_rows.append(
			{
				"name": t.name,
				"subject": t.subject,
				"project": t.project,
				"owner_name": t.get("owner_name"),
				"display_state": t.display_state,
				"anant_stage": t.anant_stage,
				"done": t.display_state in done_states if done_states else t.anant_stage == "Done",
				"late": bool(t.overdue),
				"days_late": (getdate(today()) - getdate(t.exp_end_date)).days if t.overdue else 0,
				"reviewed": t.name in reviewed_names,
				"first_pass": t.name in first_pass_names,
				"first_inspections": first[0] if first else 0,
				"first_inspections_passed": first[1] if first else 0,
			}
		)
	return {
		"states": states,
		"state_counts": state_counts,
		"state_cycle_time": _state_cycle_time([t.name for t in tasks], states),
		"stage_counts": stage_counts,
		"review_rounds": [{"rounds": k, "tasks": v} for k, v in sorted(round_hist.items())],
		"checks": checks,
		"by_project": sorted(by_project.values(), key=lambda p: -p["open"]),
		"delays": delays,
		"task_rows": task_rows,
		"total": len(tasks),
		"first_pass": {
			"reviewed": len(reviewed),
			"first_pass": len(first_pass),
			"percent": round(100 * len(first_pass) / len(reviewed), 1) if reviewed else None,
			"checks_total": first_checks["total"],
			"checks_passed": first_checks["passed"],
			"checks_percent": round(100 * first_checks["passed"] / first_checks["total"], 1)
			if first_checks["total"]
			else None,
		},
		"cycle_time": _stage_cycle_time([t.name for t in tasks]),
		"failing_points": [
			{"check_point": k, "failures": v}
			for k, v in sorted(failing_points.items(), key=lambda kv: -kv[1])[:10]
		],
		"rework_by_project": sorted(
			[
				{"project": p["project"], "reworks": p["reworks"], "avg_rounds": p["avg_rounds"], "reviewed": p["reviewed"]}
				for p in by_project.values()
			],
			key=lambda p: -p["reworks"],
		),
	}


def _stage_cycle_time(task_names: list[str]) -> dict:
	"""Average hours a task spends in In progress, In review and Changes needed, from the stage
	changes in the Anant Activity log (only finished stays are counted)."""
	from frappe.utils import get_datetime, time_diff_in_hours

	if not task_names:
		return {}
	rows = frappe.get_all(
		"Anant Activity",
		filters={"task": ["in", task_names], "activity_type": "Stage change"},
		fields=["task", "to_stage", "on"],
		order_by="task asc, creation asc",
	)
	totals: dict = {}
	for i, r in enumerate(rows[:-1]):
		nxt = rows[i + 1]
		if nxt.task != r.task or not r.to_stage:
			continue
		hours = max(time_diff_in_hours(get_datetime(nxt.on), get_datetime(r.on)), 0)
		total = totals.setdefault(r.to_stage, [0.0, 0])
		total[0] += hours
		total[1] += 1
	return {
		stage: {"avg_hours": round(totals[stage][0] / totals[stage][1], 1), "stays": totals[stage][1]}
		for stage in ("In progress", "In review", "Changes needed")
		if stage in totals
	}


def _state_cycle_time(task_names: list[str], states: list[dict]) -> dict:
	"""Average hours a task spends in each workflow state (not the first state, and not closed or
	cancelled ones), from the Anant Activity log. Older log lines without a workflow state count
	under their stage."""
	from frappe.utils import get_datetime, time_diff_in_hours

	if not task_names:
		return {}
	rows = frappe.get_all(
		"Anant Activity",
		filters={"task": ["in", task_names], "activity_type": "Stage change"},
		fields=["task", "to_stage", "workflow_state", "on"],
		order_by="task asc, creation asc",
	)
	totals: dict = {}
	for i, r in enumerate(rows[:-1]):
		nxt = rows[i + 1]
		key = r.workflow_state or r.to_stage
		if nxt.task != r.task or not key:
			continue
		hours = max(time_diff_in_hours(get_datetime(nxt.on), get_datetime(r.on)), 0)
		total = totals.setdefault(key, [0.0, 0])
		total[0] += hours
		total[1] += 1
	wanted = [m["name"] for m in states if not (m["is_start"] or m["is_closed"] or m["is_cancelled"])]
	return {
		name: {"avg_hours": round(totals[name][0] / totals[name][1], 1), "stays": totals[name][1]}
		for name in wanted
		if name in totals
	}


@frappe.whitelist(methods=["GET"])
def can_access(user: str, project: str | None = None) -> bool:
	require_duty(DUTY_DECIDE, DUTY_SETUP)
	return user_can_access_project(user, project)
