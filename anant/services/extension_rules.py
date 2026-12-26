"""Deadline extension rules: limits on asking for more time, set by administrators in Anant
Deadline Extension Rule records instead of code.

The first enabled rule that matches a task (lowest Order first) applies to its requests:

- Who can ask and Evidence required always hold: a request that breaks them is refused.
- Most days per request, Most extensions per task and Ask at least X days before the due date
  follow the rule's "If not met": the request is refused, or it goes to a higher approver (people
  with the rule's role), who decides it alone instead of the usual approval steps.

The project manager or administrator who approves decides how many days to give, up to the rule's
most days (a higher approver may give more).
"""

import frappe
from frappe import _
from collections import deque

from frappe.utils import add_days, cint, date_diff, getdate, today

DOCTYPE = "Anant Deadline Extension Rule"
BLOCK = "Block"
ESCALATE = "Send to a higher approver"
OWNER_ONLY = "Task Owner only"


def rule_for(task):
	"""The rule that applies to `task`, or None."""
	if not frappe.db.table_exists(DOCTYPE):
		return None
	for row in frappe.get_all(
		DOCTYPE,
		filters={"enabled": 1},
		fields=["name", "company", "project", "task_priority", "condition"],
		order_by="sort_order asc, name asc",
	):
		if row.company and row.company != task.get("company"):
			continue
		if row.project and row.project != task.get("project"):
			continue
		if row.task_priority and row.task_priority != task.get("priority"):
			continue
		if row.condition and not _condition_holds(row, task):
			continue
		return frappe.get_cached_doc(DOCTYPE, row.name)
	return None


def _condition_holds(row, task) -> bool:
	"""The rule's condition, read against the task's fields (`priority != "Urgent"`, or
	`doc.priority`). A condition that cannot be read does not match, and is logged."""
	values = task.as_dict() if hasattr(task, "as_dict") else dict(task)
	try:
		return bool(frappe.safe_eval(row.condition.strip(), None, {**values, "doc": frappe._dict(values)}))
	except Exception:
		frappe.log_error(title=f"Anant: deadline extension rule {row.name} has a condition that cannot be read")
		return False


def summary(task) -> dict | None:
	"""What the rule on `task` asks of a request, for the Deadline Extension dialog."""
	rule = rule_for(task)
	if not rule:
		return None
	used = approved_count(task.name)
	return {
		"name": rule.name,
		"max_days": cint(rule.max_days),
		"max_extensions": cint(rule.max_extensions),
		"extensions_used": used,
		"min_days_before_due": cint(rule.min_days_before_due),
		"evidence_required": cint(rule.evidence_required),
		"owner_only": rule.who_can_ask == OWNER_ONLY,
		"if_not_met": rule.if_not_met,
	}


def approved_count(task_name: str) -> int:
	return frappe.db.count("Anant Deadline Extension", {"task": task_name, "status": "Approved"})


def check_request(task, user: str, extra_days: int, evidence: str | None):
	"""Check a new request on `task` against its rule. Returns (rule, breaches): breaches are the
	limits it goes past, which send it to the higher approver. Refuses it outright when it breaks
	who can ask or the evidence rule, or goes past a limit under a rule that blocks."""
	rule = rule_for(task)
	if not rule:
		return None, []
	from anant.services.team import task_owner

	if rule.who_can_ask == OWNER_ONLY and task_owner(task) != user:
		frappe.throw(_("Only the Task Owner can ask for a Deadline Extension on this task."), frappe.PermissionError)
	if cint(rule.evidence_required) and not (evidence or "").strip():
		frappe.throw(_("Add evidence to ask for a Deadline Extension on this task."))

	breaches = []
	if cint(rule.max_days) and extra_days > cint(rule.max_days):
		breaches.append(_("{0} days asked, limit {1}").format(extra_days, rule.max_days))
	used = approved_count(task.name)
	if cint(rule.max_extensions) and used >= cint(rule.max_extensions):
		breaches.append(_("{0} extensions already, limit {1}").format(used, rule.max_extensions))
	if cint(rule.min_days_before_due) and task.get("exp_end_date"):
		left = date_diff(getdate(task.exp_end_date), getdate(today()))
		if left < cint(rule.min_days_before_due):
			breaches.append(_("asked {0} days before the due date, needs {1}").format(max(left, 0), rule.min_days_before_due))
	if breaches and (rule.if_not_met != ESCALATE or not rule.higher_approver_role):
		frappe.throw(_("Deadline Extension not allowed: {0}.").format("; ".join(breaches)))
	return rule, breaches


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


MAX_CASCADE_DEPTH = 20
MAX_CASCADE_TASKS = 20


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
			fields=[
				"name",
				"subject",
				"project",
				"status",
				"anant_stage",
				"exp_start_date",
				"exp_end_date",
				"is_milestone",
			],
		):
			if t.anant_stage not in CLOSED_STAGES and t.status not in ("Completed", "Cancelled"):
				info[t.name] = t
	return {"adj": adj, "info": info}


def cascade_impact(task_name: str, extra_days: int, graph: dict | None = None) -> dict:
	"""Slack-aware, cycle-safe BFS over Task Depends On showing how many open downstream tasks
	and milestones slip if `task_name` is extended by `extra_days`."""
	extra = cint(extra_days)
	empty = {"affected_count": 0, "max_slip_days": 0, "milestones_affected": [], "tasks": []}
	if not task_name or extra <= 0:
		return empty
	from anant.constants import CLOSED_STAGES

	root = (graph["info"].get(task_name) if graph else None) or frappe.db.get_value(
		"Task", task_name, ["name", "exp_start_date", "exp_end_date"], as_dict=True
	)
	if not root or not root.exp_end_date:
		return empty

	root_new_end = getdate(add_days(root.exp_end_date, extra))
	queue = deque([(task_name, root_new_end, 0)])
	best_slip: dict[str, int] = {}
	info_cache: dict[str, dict] = dict(graph["info"]) if graph else {}
	visited_edges: set[tuple[str, str]] = set()

	while queue:
		current, pred_new_end, depth = queue.popleft()
		if depth >= MAX_CASCADE_DEPTH:
			continue
		if graph is not None:
			dep_names = graph["adj"].get(current) or []
		else:
			dep_names = frappe.get_all(
				"Task Depends On",
				filters={"parenttype": "Task", "task": current},
				pluck="parent",
				distinct=True,
			)
		if not dep_names:
			continue
		if graph is None:
			to_fetch = [n for n in dep_names if n != task_name and n not in info_cache]
			if to_fetch:
				for t in frappe.get_all(
					"Task",
					filters={"name": ["in", to_fetch]},
					fields=[
						"name",
						"subject",
						"project",
						"status",
						"anant_stage",
						"exp_start_date",
						"exp_end_date",
						"is_milestone",
					],
				):
					info_cache[t.name] = t
		for dep_name in dep_names:
			if dep_name == task_name or (current, dep_name) in visited_edges:
				continue
			visited_edges.add((current, dep_name))
			dep = info_cache.get(dep_name)
			if not dep:
				continue
			if dep.anant_stage in CLOSED_STAGES or dep.status in ("Completed", "Cancelled"):
				continue
			anchor = dep.exp_start_date or dep.exp_end_date
			if not anchor:
				continue
			slip = date_diff(pred_new_end, getdate(anchor))
			if slip <= 0:
				continue
			if slip > best_slip.get(dep_name, 0):
				best_slip[dep_name] = slip
				dep_new_end = getdate(add_days(dep.exp_end_date or anchor, slip))
				queue.append((dep_name, dep_new_end, depth + 1))

	if not best_slip:
		return empty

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
	milestones = [r for r in affected if r["is_milestone"]]
	return {
		"affected_count": len(affected),
		"max_slip_days": max(r["slip_days"] for r in affected),
		"milestones_affected": milestones[:MAX_CASCADE_TASKS],
		"tasks": affected[:MAX_CASCADE_TASKS],
	}
