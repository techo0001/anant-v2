"""Deadline Extension rules: the Deadline Extension feature of Anant Rules (services/rules.py).

The first enabled Anant Rule for Deadline Extension that matches a task applies to its requests.
Each limit in its Limits table either blocks the request or refers it to a higher approver
(people with the rule's Higher Approver Role), who decides it alone instead of the usual approval
steps. The project manager or administrator who approves decides how many days to give, up to the
rule's Maximum days per request (a higher approver may give more).
"""

import frappe
from frappe import _
from frappe.utils import cint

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
