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
from frappe.utils import cint, date_diff, getdate, today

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
	"""What the rule on `task` asks of a request, for the Ask for more time dialog."""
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
		frappe.throw(_("Only the Task Owner can ask for more time on this task ({0}).").format(rule.name), frappe.PermissionError)
	if cint(rule.evidence_required) and not (evidence or "").strip():
		frappe.throw(_("Add evidence to ask for more time on this task ({0}).").format(rule.name))

	breaches = []
	if cint(rule.max_days) and extra_days > cint(rule.max_days):
		breaches.append(_("Asks for {0} days; the rule allows up to {1} per request.").format(extra_days, rule.max_days))
	used = approved_count(task.name)
	if cint(rule.max_extensions) and used >= cint(rule.max_extensions):
		breaches.append(_("This task already had {0} extensions; the rule allows {1}.").format(used, rule.max_extensions))
	if cint(rule.min_days_before_due) and task.get("exp_end_date"):
		left = date_diff(getdate(task.exp_end_date), getdate(today()))
		if left < cint(rule.min_days_before_due):
			breaches.append(
				_("Asked {0} days before the due date; the rule asks for at least {1}.").format(max(left, 0), rule.min_days_before_due)
			)
	if breaches and (rule.if_not_met != ESCALATE or not rule.higher_approver_role):
		frappe.throw(_("This request does not meet the rule {0}:").format(rule.name) + "<br>" + "<br>".join(breaches))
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


def is_higher_approver(user: str, ext) -> bool:
	if user == "Administrator":
		return True
	role = ext.get("higher_approver_role")
	return bool(role) and role in frappe.get_roles(user)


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
