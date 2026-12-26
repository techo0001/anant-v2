"""Smart Focus ranking and cross-project load visibility for big teams.

Everything here is deterministic, transparent, and runs in constant query count (never N+1) so
My Work and Team Board stay fast even when users work across dozens of projects and tasks."""

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, today

from anant.constants import CLOSED_STAGES, STAGE_CHANGES

PRIORITY_WEIGHT = {
	"Urgent": 20,
	"High": 12,
	"Medium": 5,
	"Low": 0,
}

# Soft workload thresholds across all active projects (used for load badges, never hard blocks).
LOAD_LIGHT_MAX = 5
LOAD_BALANCED_MAX = 12
LOAD_HEAVY_MAX = 20


def load_level(open_count: int) -> str:
	if open_count <= LOAD_LIGHT_MAX:
		return "Light"
	if open_count <= LOAD_BALANCED_MAX:
		return "Balanced"
	if open_count <= LOAD_HEAVY_MAX:
		return "Heavy"
	return "Overloaded"


def priority_score(task, ref_date=None) -> tuple[int, list[str]]:
	"""Deterministic urgency and impact score for a single open task, plus short reason labels."""
	ref = getdate(ref_date or today())
	score = 0
	reasons: list[str] = []

	due = task.get("exp_end_date")
	if due:
		days_left = date_diff(getdate(due), ref)
		if days_left < 0:
			overdue_days = abs(days_left)
			score += 50 + min(overdue_days * 3, 30)
			reasons.append(_("Overdue by {0} days").format(overdue_days) if overdue_days > 1 else _("Overdue by 1 day"))
		elif days_left == 0:
			score += 35
			reasons.append(_("Due today"))
		elif days_left <= 2:
			score += 20
			reasons.append(_("Due in {0} days").format(days_left) if days_left > 1 else _("Due tomorrow"))
		elif days_left <= 7:
			score += 8

	needed = task.get("needed_by") or []
	if needed:
		score += 15 * min(len(needed), 3)
		reasons.append(_("Blocking {0} task(s)").format(len(needed)))

	if task.get("anant_stage") == STAGE_CHANGES:
		score += 25
		reasons.append(_("Amendment Required"))

	p_weight = PRIORITY_WEIGHT.get(task.get("priority") or "", 0)
	if p_weight:
		score += p_weight
		if task.get("priority") in ("Urgent", "High"):
			reasons.append(_(task.get("priority")))

	if cint(task.get("is_milestone")):
		score += 15
		reasons.append(_("Milestone"))

	blocked = task.get("blocked_by") or []
	if blocked:
		score -= 40
		reasons.append(_("Blocked by {0} task(s)").format(len(blocked)))

	return score, reasons


def focus_today(tasks: list, limit: int = 7, ref_date=None) -> list[dict]:
	"""Top open tasks a user should focus on right now, ranked by urgency, downstream impact, and
	unblocked readiness."""
	ref = getdate(ref_date or today())
	ranked = []
	for t in tasks or []:
		if t.get("is_closed") or t.get("anant_stage") in CLOSED_STAGES:
			continue
		score, reasons = priority_score(t, ref_date=ref)
		ranked.append(
			{
				"name": t.get("name"),
				"subject": t.get("subject"),
				"project": t.get("project"),
				"company": t.get("company"),
				"anant_stage": t.get("anant_stage"),
				"display_state": t.get("display_state"),
				"exp_end_date": t.get("exp_end_date"),
				"priority": t.get("priority"),
				"my_role": t.get("my_role"),
				"overdue": bool(t.get("overdue")),
				"blocked_count": len(t.get("blocked_by") or []),
				"blocking_count": len(t.get("needed_by") or []),
				"focus_score": score,
				"focus_reasons": reasons,
			}
		)
	ranked.sort(
		key=lambda row: (
			row["blocked_count"] > 0,
			-row["focus_score"],
			str(row.get("exp_end_date") or "9999-12-31"),
			row["name"] or "",
		)
	)
	return ranked[: max(1, cint(limit) or 7)]


def cross_project_load(users: list[str], ref_date=None, companies: list[str] | None = None) -> dict[str, dict]:
	"""Global open workload per user across active projects (scoped to allowed companies when
	specified), excluding Completed/Cancelled projects."""
	clean = sorted({u for u in (users or []) if u})
	if not clean:
		return {}
	ref = getdate(ref_date or today())
	out = {
		u: {
			"user": u,
			"global_open": 0,
			"global_overdue": 0,
			"active_projects": 0,
			"load_level": load_level(0),
		}
		for u in clean
	}
	members = frappe.get_all(
		"Anant Task Member",
		filters={"parenttype": "Task", "user": ["in", clean]},
		fields=["parent", "user"],
	)
	if not members:
		return out
	task_names = list({m.parent for m in members if m.parent})
	task_filters = {
		"name": ["in", task_names],
		"is_template": 0,
		"anant_stage": ["not in", list(CLOSED_STAGES)],
		"status": ["not in", ["Completed", "Cancelled"]],
	}
	if companies is not None:
		task_filters["company"] = ["in", list(companies) or [""]]
	raw_tasks = frappe.get_all(
		"Task",
		filters=task_filters,
		fields=["name", "project", "exp_end_date"],
	)
	project_names = list({t.project for t in raw_tasks if t.project})
	closed_projects = set()
	if project_names:
		closed_projects = set(
			frappe.get_all(
				"Project",
				filters={"name": ["in", project_names], "status": ["in", ["Completed", "Cancelled"]]},
				pluck="name",
			)
		)
	open_tasks = {t.name: t for t in raw_tasks if not t.project or t.project not in closed_projects}
	projects_by_user: dict[str, set[str]] = {u: set() for u in clean}
	seen_pair: set[tuple[str, str]] = set()
	for m in members:
		t = open_tasks.get(m.parent)
		if not t or (m.user, m.parent) in seen_pair:
			continue
		seen_pair.add((m.user, m.parent))
		entry = out[m.user]
		entry["global_open"] += 1
		if t.exp_end_date and getdate(t.exp_end_date) < ref:
			entry["global_overdue"] += 1
		if t.project:
			projects_by_user[m.user].add(t.project)
	for u, entry in out.items():
		entry["active_projects"] = len(projects_by_user[u])
		entry["load_level"] = load_level(entry["global_open"])
	return out
