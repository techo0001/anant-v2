"""Helpers shared by the feature modules."""

import frappe
from frappe import _

from anant.constants import CAN_DECIDE
from anant.services.access import user_can_access_project, users_with_access


def get_task(name: str, ptype: str = "read"):
	"""Load a Task the signed-in user may open (role permission or a share)."""
	if not name or not frappe.db.exists("Task", name):
		frappe.throw(_("Task {0} was not found.").format(name), frappe.DoesNotExistError)
	task = frappe.get_doc("Task", name)
	task.check_permission(ptype)
	return task


def people_with_access_on(task, key: str, exclude=()) -> list[str]:
	"""Users with the Anant permission `key` who may see the task's project, minus `exclude`."""
	exclude = set(exclude or ())
	return [
		u
		for u in users_with_access(key)
		if u not in exclude and user_can_access_project(u, task.get("project"), task.get("company"))
	]


def deciders_for(task, exclude=()) -> list[str]:
	return people_with_access_on(task, CAN_DECIDE, exclude)


def approvers_for(task, exclude=()) -> list[str]:
	"""Who to ask for a decision on a request: the project managers who can see the task, and the
	Administrator login, which has every permission and sees every request on Approvals (it is left out
	of deciders_for, which also picks people to give work to)."""
	from anant.services.team import involved_users

	# nobody decides on a request on a task they are on, or were on (audit F-18)
	exclude = set(exclude or ()) | set(involved_users(task))
	out = deciders_for(task, exclude)
	if "Administrator" not in exclude and "Administrator" not in out:
		out.append("Administrator")
	return out


def not_on_own_task(task, action: str, exc=frappe.ValidationError):
	"""Separation of duties: nobody reviews, inspects or approves a task they are on, or were on."""
	from anant.services.team import former_members, is_member

	me = frappe.session.user
	if me == "Administrator":
		return
	if is_member(task, me):
		frappe.throw(_("You are one of this task's users, so you cannot {0} it.").format(_(action)), exc)
	if me in former_members(task):
		frappe.throw(_("You were one of this task's users, so you cannot {0} it.").format(_(action)), exc)


def full_name(user: str | None) -> str:
	if not user:
		return ""
	return frappe.utils.get_fullname(user)


def pct(value) -> str:
	"""A share of work for messages: 5 for 5.0, 12.5 for 12.5 (the % sign is in the message)."""
	return f"{frappe.utils.flt(value, 2):g}"


def per_user_limit(limit: int, seconds: int):
	"""Frappe's rate limit, counted per signed-in user (Frappe 16 from September 2026), or per IP
	address on an older Frappe 16 that cannot count per user. Tests and background jobs are never
	limited (there is no request)."""
	from frappe.rate_limiter import rate_limit

	try:
		return rate_limit(limit=limit, seconds=seconds, ip_based=False, user_based=True)
	except TypeError:
		return rate_limit(limit=limit, seconds=seconds)
