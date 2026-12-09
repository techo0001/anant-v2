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
		# Administrator holds every role but is not a person to give work to
		filters={"name": ["in", [u for u in users if u not in ("Administrator", "Guest")] or [""]], "enabled": 1, "user_type": "System User"},
		pluck="name",
	)


def home_page(user: str | None = None) -> str | None:
	held = set(get_user_duties(user))
	for duty, page in HOME_BY_DUTY:
		if duty in held:
			return page
	return None


def _allowed(user: str, doctype: str) -> list[str]:
	"""Values a user is limited to by User Permissions on `doctype` (empty list: not limited)."""
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	return [p.get("doc") for p in get_user_permissions(user).get(doctype, [])]


def visible_companies(user: str | None = None) -> list[str] | None:
	"""Companies the user is limited to, or None when User Permissions do not limit them."""
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	return _allowed(user, "Company") or None


def visible_projects(user: str | None = None) -> list[str] | None:
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	return _allowed(user, "Project") or None


def user_can_access_company(user: str, company: str | None) -> bool:
	if not company or user == "Administrator":
		return True
	allowed = _allowed(user, "Company")
	return not allowed or company in allowed


def user_can_access_project(user: str, project: str | None, company: str | None = None) -> bool:
	"""True when User Permissions hide neither the project nor its company.

	A task with no project is only limited by its own company (if one is given).
	"""
	if user == "Administrator":
		return True
	if project:
		allowed = _allowed(user, "Project")
		if allowed and project not in allowed:
			return False
		company = company or frappe.db.get_value("Project", project, "company")
	return user_can_access_company(user, company)


def require_access(task, user: str | None = None):
	"""Throw PermissionError unless the user may see the task's project and company."""
	user = user or frappe.session.user
	if not user_can_access_project(user, task.get("project"), task.get("company")):
		frappe.throw(_("You cannot see this task's project or company."), frappe.PermissionError)
