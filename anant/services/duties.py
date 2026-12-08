"""Duties: the only way Anant decides who may do what beyond ERPNext's own permissions.

Anant Settings has a Duties table (duty -> role). A user holds a duty when they have any role
mapped to it. Administrator holds every duty.
"""

import frappe
from frappe import _

from anant.constants import DUTIES, HOME_BY_DUTY

CACHE_KEY = "anant:duty_roles"


def get_duty_roles() -> dict[str, set[str]]:
	cached = frappe.cache.get_value(CACHE_KEY)
	if cached is not None:
		return {k: set(v) for k, v in cached.items()}
	rows = frappe.get_all(
		"Anant Duty Role",
		filters={"parenttype": "Anant Settings", "parent": "Anant Settings"},
		fields=["duty", "role"],
	)
	result: dict[str, set[str]] = {d: set() for d in DUTIES}
	for row in rows:
		result.setdefault(row.duty, set()).add(row.role)
	frappe.cache.set_value(CACHE_KEY, {k: sorted(v) for k, v in result.items()})
	return result


def clear_cache():
	frappe.cache.delete_value(CACHE_KEY)


def get_user_duties(user: str | None = None) -> list[str]:
	user = user or frappe.session.user
	if user == "Administrator":
		return list(DUTIES)
	roles = set(frappe.get_roles(user))
	return [duty for duty, duty_roles in get_duty_roles().items() if roles & duty_roles]


def has_duty(duty: str, user: str | None = None) -> bool:
	return duty in get_user_duties(user)


def require_duty(*duties: str, user: str | None = None):
	"""Throw PermissionError unless the user holds at least one of the duties."""
	held = set(get_user_duties(user))
	if not held.intersection(duties):
		frappe.throw(
			_("You need the duty '{0}' to do this. Ask your Anant administrator.").format(_(duties[0])),
			frappe.PermissionError,
		)


def users_with_duty(duty: str) -> list[str]:
	roles = get_duty_roles().get(duty) or set()
	if not roles:
		return []
	users = frappe.get_all(
		"Has Role",
		filters={"parenttype": "User", "role": ["in", list(roles)]},
		pluck="parent",
		distinct=True,
	)
	if not users:
		return []
	return frappe.get_all(
		"User",
		filters={"name": ["in", users], "enabled": 1, "user_type": "System User"},
		pluck="name",
	)


def home_page(user: str | None = None) -> str | None:
	held = set(get_user_duties(user))
	for duty, page in HOME_BY_DUTY:
		if duty in held:
			return page
	return None


def user_can_access_project(user: str, project: str | None) -> bool:
	"""True when User Permissions do not hide the project (or the task has no project)."""
	if not project:
		return True
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	perms = get_user_permissions(user)
	allowed = [p.get("doc") for p in perms.get("Project", [])]
	if not allowed:
		return True
	return project in allowed
