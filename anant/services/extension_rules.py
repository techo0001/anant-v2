"""Deadline Extension rules: the Deadline Extension feature of Anant Rules (services/rules.py).

The first enabled Anant Rule for Deadline Extension that matches a task applies to its requests.
Each limit in its Limits table either blocks the request or refers it to a higher approver
(people with the rule's Higher Approver Role), who decides it alone instead of the usual approval
steps. The project manager or administrator who approves decides how many days to give, up to the
rule's Maximum days per request (a higher approver may give more).
"""

from collections import deque

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, getdate

from anant.services import rules

MAX_DAYS = "Maximum days per request"


def rule_for(task):
	"""The rule that applies to `task`, or None."""
	return rules.rule_for(rules.DEADLINE_EXTENSION, task)


def max_days(rule) -> int:
	return cint(rules.value(rule, MAX_DAYS))


def summary(task) -> dict | None:
	"""What the rule on `task` asks of a request, for the Deadline Extension dialog."""
	rule = rule_for(task)
	if not rule:
		return None
	refers = [r.limit for r in rule.limits if r.if_not_met == rules.REFER]
	return {
		"name": rule.name,
		"max_days": max_days(rule),
		"max_extensions": cint(rules.value(rule, "Maximum extensions per task")),
		"extensions_used": approved_count(task.name),
		"min_days_before_due": cint(rules.value(rule, "Minimum notice before due date (days)")),
		"evidence_required": 1 if rules.has(rule, "Evidence required") else 0,
		"owner_only": rules.has(rule, "Restricted to the Task Owner"),
		"refers": bool(refers and rule.higher_approver_role),
	}


def approved_count(task_name: str) -> int:
	return rules.extension_count(task_name)


def check_request(task, user: str, extra_days: int, evidence: str | None):
	"""Check a new request on `task` against its rule. Returns (rule, breaches): breaches are the
	limits it goes past that send it to the higher approver. Limits set to Block refuse it."""
	out = rules.check_extension(task, user, extra_days, evidence)
	if not out:
		return None, []
	return out.rule, out.refer


def higher_approvers(ext, task) -> list[str]:
	"""People with the request's higher approver role who may decide it: enabled desk users who can
	see the project and are not on the task."""
	if not ext.get("higher_approver_role"):
		return []
	from anant.services.access import user_can_access_project
	from anant.services.team import involved_users

	exclude = {ext.requested_by, *involved_users(task)}
	users = frappe.get_all(
		"Has Role", filters={"parenttype": "User", "role": ext.higher_approver_role}, pluck="parent", distinct=True
	)
	users = frappe.get_all(
		"User", filters={"enabled": 1, "user_type": "System User", "name": ["in", users or [""]]}, pluck="name"
	)
	return [
		u
		for u in sorted(users)
		if u not in exclude and u != "Administrator" and user_can_access_project(u, task.get("project"), task.get("company"))
	]


def is_higher_approver(user: str, ext, own_only: bool = False) -> bool:
	if user == "Administrator":
		return True
	role = ext.get("higher_approver_role")
	if not role:
		return False
	if own_only:
		from anant.services.access import own_roles

		return role in own_roles(user)
	return role in frappe.get_roles(user)


def decide_alone(ext, approve: bool):
	"""A higher approver's decision: take the request's workflow steps through to Approved (or
	Rejected) in one go, whatever step it was waiting at."""
	from anant.services import extension_flow
	from anant.services.access import lent_roles

	wf = extension_flow.workflow()
	roles = [t.allowed for t in wf.transitions] if wf else []
	for _step in range(10):
		if ext.status != "Waiting for approval":
			break
		step = extension_flow.pick(ext, roles, approve)
		if not step:
			frappe.throw(_("The approval workflow has no step to {0} this request.").format(_("approve") if approve else _("reject")))
		# the standard workflow checks the step's role on save; the higher approver may not hold it
		with lent_roles({step.allowed}):
			extension_flow.run(ext, step)
	return ext


MAX_CASCADE_TASKS = 20
CASCADE_FIELDS = [
	"name",
	"subject",
	"project",
	"company",
	"status",
	"anant_stage",
	"exp_start_date",
	"exp_end_date",
	"is_milestone",
]


def load_open_dependency_graph() -> dict:
	"""Pre-load Task Depends On edges and open task metadata once for batch cascade checks."""
	from anant.constants import CLOSED_STAGES

	adj: dict[str, list[str]] = {}
	for r in frappe.get_all("Task Depends On", filters={"parenttype": "Task"}, fields=["parent", "task"]):
		if r.task and r.parent:
			adj.setdefault(r.task, []).append(r.parent)
	task_names = list({n for k, vals in adj.items() for n in (k, *vals)})
	info = {}
	if task_names:
		for t in frappe.get_all(
			"Task",
			filters={"name": ["in", task_names]},
			fields=CASCADE_FIELDS,
		):
			if t.anant_stage not in CLOSED_STAGES and t.status not in ("Completed", "Cancelled"):
				info[t.name] = t
	return {"adj": adj, "info": info}


def cascade_impact(task_name: str, extra_days: int, graph: dict | None = None) -> dict:
	"""How many open downstream tasks and milestones slip if `task_name` is extended by `extra_days`.

	Only the delay the extension adds is counted: a task slips by no more than the one before it,
	less any slack between them, and an overlap already in the plan is not a delay. A task reached
	by several paths takes the longest delay, which is passed on again when it grows. No delay can
	exceed `extra_days`, so this ends even when tasks depend on each other in a circle.

	The day counts match what ERPNext does when the extension is approved: a dependent task that
	would start on or before the new end date is moved to the day after it.

	The counts cover every affected task; the tasks named are only those whose project and company
	the signed-in user may see."""
	extra = cint(extra_days)
	empty = {"affected_count": 0, "max_slip_days": 0, "milestone_count": 0, "milestones_affected": [], "tasks": []}
	if not task_name or extra <= 0:
		return empty
	from anant.constants import CLOSED_STAGES

	root = (graph["info"].get(task_name) if graph else None) or frappe.db.get_value(
		"Task", task_name, ["name", "exp_start_date", "exp_end_date"], as_dict=True
	)
	if not root or not root.exp_end_date:
		return empty

	info_cache: dict[str, dict] = dict(graph["info"]) if graph else {}
	dependents: dict[str, list[str]] = {}

	def dependents_of(name: str) -> list[str]:
		if graph is not None:
			return graph["adj"].get(name) or []
		if name not in dependents:
			dependents[name] = frappe.get_all(
				"Task Depends On",
				filters={"parenttype": "Task", "task": name},
				pluck="parent",
				distinct=True,
			)
			to_fetch = [n for n in dependents[name] if n != task_name and n not in info_cache]
			if to_fetch:
				for t in frappe.get_all(
					"Task",
					filters={"name": ["in", to_fetch]},
					fields=CASCADE_FIELDS,
				):
					info_cache[t.name] = t
		return dependents[name]

	best_slip: dict[str, int] = {}
	queue = deque([task_name])
	while queue:
		current = queue.popleft()
		if current == task_name:
			delay, old_end = extra, getdate(root.exp_end_date)
		else:
			pred = info_cache[current]
			delay, old_end = best_slip[current], getdate(pred.exp_end_date or pred.exp_start_date)
		new_end = getdate(add_days(old_end, delay))
		for dep_name in dependents_of(current):
			if dep_name == task_name:
				continue
			dep = info_cache.get(dep_name)
			if not dep:
				continue
			if dep.anant_stage in CLOSED_STAGES or dep.status in ("Completed", "Cancelled"):
				continue
			if dep.exp_start_date:
				# it can start the day after the new end, at the earliest
				slip = date_diff(new_end, getdate(dep.exp_start_date)) + 1
			elif dep.exp_end_date:
				slip = date_diff(new_end, getdate(dep.exp_end_date))
			else:
				continue
			slip = min(delay, slip)
			if slip > best_slip.get(dep_name, 0):
				best_slip[dep_name] = slip
				queue.append(dep_name)

	if not best_slip:
		return empty

	from anant.services.access import user_can_access_project

	affected = []
	for name, slip in best_slip.items():
		d = info_cache[name]
		affected.append(
			{
				"name": d.name,
				"subject": d.subject,
				"project": d.project,
				"is_milestone": cint(d.is_milestone),
				"slip_days": slip,
				"exp_end_date": str(d.exp_end_date) if d.exp_end_date else None,
			}
		)
	affected.sort(key=lambda r: (-r["is_milestone"], -r["slip_days"], r["name"]))
	user = frappe.session.user
	visible = [
		r for r in affected if user_can_access_project(user, r["project"], info_cache[r["name"]].get("company"))
	]
	return {
		"affected_count": len(affected),
		"max_slip_days": max(r["slip_days"] for r in affected),
		"milestone_count": len([r for r in affected if r["is_milestone"]]),
		"milestones_affected": [r for r in visible if r["is_milestone"]][:MAX_CASCADE_TASKS],
		"tasks": visible[:MAX_CASCADE_TASKS],
	}
