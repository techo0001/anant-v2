"""Duties: the only way Anant decides who may do what beyond ERPNext's own permissions.

Anant Settings has a Duties table (duty -> role). A user holds a duty when they have any role
mapped to it. Administrator holds every duty.
"""

from contextlib import contextmanager

import frappe
from frappe import _

from anant.constants import DUTIES, HOME_BY_DUTY

CACHE_KEY = "anant:duty_roles"
NOT_DELEGATED = {"Manage Anant setup"}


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


# roles that cover everyone (or nobody in particular): giving them a duty would open Anant's
# screens, and the Project access that comes with duties, to every user or to visitors
NEVER_DUTY_ROLES = ("Guest", "All", "Administrator", "Desk User")


def role_may_hold_duties(role: str) -> bool:
	if not role or role in NEVER_DUTY_ROLES:
		return False
	desk = frappe.db.get_value("Role", role, "desk_access")
	return desk is not None and bool(int(desk))


def check_role_may_hold_duties(role: str):
	if not role_may_hold_duties(role):
		frappe.throw(
			_("{0} cannot hold an Anant duty: pick a role given to particular people who use the desk.").format(role),
			frappe.PermissionError,
		)


def clear_cache():
	frappe.cache.delete_value(CACHE_KEY)


def get_user_duties(user: str | None = None, own_only: bool = False, company: str | None = None) -> list[str]:
	"""Duties from the user's roles, plus, while they act for someone who is away (Anant
	Delegation), that person's duties. own_only leaves delegated duties out. With company, only
	delegations that cover that company count (a delegation for one company never gives duties
	on another company's tasks)."""
	user = user or frappe.session.user
	if user == "Administrator":
		return list(DUTIES)
	held = _own_duties(user)
	if not own_only:
		for row in delegations_to(user):
			if company and row.company and row.company != company:
				continue
			# setting Anant up is never handed on while someone is away
			held |= _own_duties(row.from_user) - NOT_DELEGATED
	return [d for d in DUTIES if d in held] + sorted(held - set(DUTIES))


def _own_duties(user: str) -> set[str]:
	if user == "Administrator":
		return set(DUTIES)
	roles = set(frappe.get_roles(user))
	return {duty for duty, duty_roles in get_duty_roles().items() if roles & duty_roles}


def has_duty(duty: str, user: str | None = None, own_only: bool = False, company: str | None = None) -> bool:
	return duty in get_user_duties(user, own_only=own_only, company=company)


# ---------------------------------------------------------------- out-of-office delegation


def clear_delegation_cache():
	if hasattr(frappe.local, "anant_delegations"):
		frappe.local.anant_delegations = {}


def delegations_to(user: str) -> list:
	"""Active delegations naming `user` as the person acting, for today."""
	cache = getattr(frappe.local, "anant_delegations", None)
	if cache is None:
		cache = frappe.local.anant_delegations = {}
	if user not in cache:
		day = frappe.utils.today()
		cache[user] = (
			frappe.get_all(
				"Anant Delegation",
				filters={"to_user": user, "active": 1, "from_date": ["<=", day], "to_date": [">=", day]},
				fields=["name", "from_user", "company"],
			)
			if frappe.db.table_exists("Anant Delegation")
			else []
		)
	return cache[user]


def acting_for(duty: str, company: str | None = None, user: str | None = None) -> str | None:
	"""The person `user` acts for when the duty is not their own (None when it is their own, or
	when no delegation covers it for this company)."""
	user = user or frappe.session.user
	if duty in _own_duties(user) or duty in NOT_DELEGATED:
		return None
	for row in delegations_to(user):
		if row.company and company and row.company != company:
			continue
		if duty in _own_duties(row.from_user):
			return row.from_user
	return None


def acting_for_workflow_roles(roles, company: str | None = None, user: str | None = None) -> str | None:
	"""The person `user` covers for (Out of office) who holds one of the workflow roles `roles`,
	when `user` does not hold one themselves. None when they hold one, or no delegation covers it
	for this company."""
	import frappe.permissions as perms

	user = user or frappe.session.user
	roles = set(roles or ())
	if not roles or user == "Administrator" or set(perms.get_roles(user)) & roles:
		return None
	for row in delegations_to(user):
		if row.company and company and row.company != company:
			continue
		if set(perms.get_roles(row.from_user)) & roles:
			return row.from_user
	return None


def can_act(duty: str, company: str | None = None, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return duty in _own_duties(user) or bool(acting_for(duty, company, user))


def check_delegation(task, *duties: str) -> str | None:
	"""Before a delegate acts on a task: the delegation must cover the task's company, and the
	person they act for must not be on the task either. Returns that person (or None when the
	user holds one of the duties themselves)."""
	from anant.services.team import is_involved

	user = frappe.session.user
	frappe.flags.anant_acting_for = None
	own = _own_duties(user)
	if user == "Administrator" or own.intersection(duties):
		return None
	boss = next((b for b in (acting_for(d, task.get("company"), user) for d in duties) if b), None)
	if not boss:
		frappe.throw(
			_("You need the duty '{0}' for this company to do this.").format(_(duties[0])),
			frappe.PermissionError,
		)
	if is_involved(task, boss):
		frappe.throw(
			_("You are acting for {0}, who is one of this task's users, so you cannot decide on it.").format(
				frappe.utils.get_fullname(boss)
			),
			frappe.PermissionError,
		)
	frappe.flags.anant_acting_for = boss
	return boss


# Request flags that carry one action's state between modules (who a delegate acts for, the
# reason being written, which step is running). Every action clears them all when it ends.
ACTION_FLAGS = (
	"anant_acting_for",
	"anant_amendment_notes",
	"anant_decision_in_progress",
	"anant_extension_in_progress",
	"anant_level_action",
	"anant_level_notes",
	"anant_submission_notes",
)


def clear_action_flags():
	for flag in ACTION_FLAGS:
		frappe.flags[flag] = None


def clears_acting_for(fn):
	"""Forget one action's request flags once it ends, whether it worked or not, so the next action
	(bulk actions run many in one request) starts clean, even when the first one failed before it
	reached its own try block (audit F-16). Actions called from inside another action leave the
	flags to the outer one."""
	from functools import wraps

	@wraps(fn)
	def wrapper(*args, **kwargs):
		depth = getattr(frappe.local, "anant_action_depth", 0)
		frappe.local.anant_action_depth = depth + 1
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.local.anant_action_depth = depth
			if depth == 0:
				clear_action_flags()

	return wrapper


# Roles a delegate never borrows, whatever the person they cover holds.
NEVER_BORROWED = {"System Manager", "Administrator", "Anant Administrator", "All", "Guest", "Desk User"}


def _delegable_roles() -> set[str]:
	"""Roles a delegate may borrow: those the active Task workflow gives steps to, and those that
	hold an Anant duty other than setting Anant up. Never an administrator role."""
	from anant.constants import DUTY_SETUP

	allowed = set()
	workflow = frappe.db.get_value("Workflow", {"document_type": "Task", "is_active": 1}, "name")
	if workflow:
		allowed |= {t.allowed for t in frappe.get_cached_doc("Workflow", workflow).transitions}
	duty_roles = get_duty_roles()
	setup_roles = set(duty_roles.get(DUTY_SETUP, set()))
	for duty, roles in duty_roles.items():
		if duty != DUTY_SETUP:
			allowed |= set(roles) - setup_roles
	return allowed - NEVER_BORROWED


_ROLE_HOOKS_INSTALLED = False


def _install_role_hooks():
	"""Wrap frappe.get_roles once. The wrapper adds borrowed roles only for the request that set
	them (frappe.local is per request and per thread), so a second thread or greenlet in the same
	worker never sees another user's borrowed roles (audit F-13)."""
	global _ROLE_HOOKS_INSTALLED
	if _ROLE_HOOKS_INSTALLED:
		return
	import frappe.permissions as perms

	def wrap(base):
		def roles(username=None, *args, **kwargs):
			out = base(username, *args, **kwargs)
			state = getattr(frappe.local, "anant_borrowed_roles", None)
			if state:
				me, extra = state
				if (username or frappe.session.user) == me:
					return sorted(set(out) | extra)
			return out

		roles._anant_wrapped = True
		return roles

	if not getattr(perms.get_roles, "_anant_wrapped", False):
		perms.get_roles = wrap(perms.get_roles)
	if not getattr(frappe.get_roles, "_anant_wrapped", False):
		frappe.get_roles = wrap(frappe.get_roles)
	_ROLE_HOOKS_INSTALLED = True


@contextmanager
def acting_roles(boss: str | None):
	"""While a delegate acts for `boss` on one task (after check_delegation), ERPNext's workflow
	sees the delegate with the boss's roles too, so the boss's workflow steps can be taken. Only
	for the signed-in user, only in this request and only inside this block."""
	if not boss:
		yield
		return
	import frappe.permissions as perms

	_install_role_hooks()
	me = frappe.session.user
	before = getattr(frappe.local, "anant_borrowed_roles", None)
	frappe.local.anant_borrowed_roles = None  # the boss's own roles, unborrowed
	extra = set(perms.get_roles(boss)) & _delegable_roles()
	frappe.local.anant_borrowed_roles = (me, extra)
	try:
		yield
	finally:
		frappe.local.anant_borrowed_roles = before


def can_act_on(task, duty: str, user: str | None = None) -> bool:
	"""Holds the duty for this task: their own, or through a delegation that covers the task's
	company from someone who is not on the task."""
	from anant.services.team import is_involved

	user = user or frappe.session.user
	if user == "Administrator" or duty in _own_duties(user):
		return True
	boss = acting_for(duty, task.get("company"), user)
	return bool(boss) and not is_involved(task, boss)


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
