"""Who may do what in Anant, on top of the roles and permissions every site already has.

Each thing Anant lets people do is a permission on a doctype (constants.ACCESS_RULES), given to
roles in Role Permission Manager: standard ones such as write on Anant Settings, and the
Permission Types Anant ships ("decide" and "review" on Anant Review Round, "inspect" and "manage"
on the inspections, "work" and "assign_users" on Task, "nominate" on Anant Handover). A user has
access when one of their roles has that permission at level 0. Administrator has every access.
"""

from contextlib import contextmanager

import frappe
from frappe import _

from anant.constants import ACCESS_KEYS, ACCESS_LABELS, ACCESS_RULES, HOME_BY_ACCESS

# Out of office hands on everything the person away has, setting Anant up included (their roles
# too: delegation_roles). Kept as a set so a permission can be held back again in one place.
NOT_DELEGATED: set[str] = set()

# roles that cover everyone (or nobody in particular): a permission given to them would open
# Anant's screens, and the Project access that comes with them, to every user or to visitors
NEVER_ACCESS_ROLES = ("Guest", "All", "Administrator", "Desk User")


def label(key: str) -> str:
	return _(ACCESS_LABELS.get(key, key))


def roles_with(key: str) -> set[str]:
	"""Roles that have the permission behind `key` (level 0), from the doctype's own permission
	rows, or the site's own rows when it changed them in Role Permission Manager."""
	doctype, ptype = ACCESS_RULES[key]
	if not frappe.db.exists("DocType", doctype):
		return set()
	desk = _desk_roles()
	return {
		p.role
		for p in frappe.get_meta(doctype).get("permissions")
		if not p.permlevel and p.get(ptype) and p.role in desk and p.role not in NEVER_ACCESS_ROLES
	}


def _desk_roles() -> set[str]:
	cache = getattr(frappe.local, "anant_desk_roles", None)
	if cache is None:
		cache = frappe.local.anant_desk_roles = set(
			frappe.get_all("Role", filters={"desk_access": 1, "disabled": 0}, pluck="name")
		)
	return cache


def access_roles() -> dict[str, set[str]]:
	"""Every access key with the roles that have it (cached per request)."""
	cache = getattr(frappe.local, "anant_access_roles", None)
	if cache is None:
		cache = frappe.local.anant_access_roles = {key: roles_with(key) for key in ACCESS_KEYS}
	return {k: set(v) for k, v in cache.items()}


def role_may_have_access(role: str) -> bool:
	if not role or role in NEVER_ACCESS_ROLES:
		return False
	desk = frappe.db.get_value("Role", role, "desk_access")
	return desk is not None and bool(int(desk))


def check_role_may_have_access(role: str):
	if not role_may_have_access(role):
		frappe.throw(
			_("Anant permissions cannot be assigned to {0}. Select a role with desk access that is assigned to individual users.").format(role),
			frappe.PermissionError,
		)


def clear_cache(*args, **kwargs):
	frappe.local.anant_access_roles = None
	frappe.local.anant_desk_roles = None


def access_list(user: str | None = None, own_only: bool = False, company: str | None = None) -> list[str]:
	"""Access keys from the user's roles, plus, while they act for someone who is away (Anant
	Delegation), that person's. own_only leaves delegated access out. With company, only
	delegations that cover that company count (a delegation for one company never gives access
	on another company's tasks)."""
	user = user or frappe.session.user
	if user == "Administrator":
		return list(ACCESS_KEYS)
	held = _own_access(user)
	if not own_only:
		for row in delegations_to(user):
			if company and row.company and row.company != company:
				continue
			# setting Anant up is never handed on while someone is away
			held |= _own_access(row.from_user) - NOT_DELEGATED
	return [d for d in ACCESS_KEYS if d in held]


def _own_access(user: str) -> set[str]:
	if user == "Administrator":
		return set(ACCESS_KEYS)
	# roles held only while standing in for someone count as theirs (through the delegation), so
	# what is done with them is marked as acting for that person and stays in their company
	roles = own_roles(user)
	return {key for key, key_roles in access_roles().items() if roles & key_roles}


def own_roles(user: str | None = None) -> set[str]:
	"""The user's roles without those an Out of office lends them (delegation_roles). Anant decides
	whose step something is from these, so a stand-in acts for the person away (marked so, in their
	company, never on their own tasks); Frappe's own permission checks see every role."""
	from anant.services.delegation_roles import roles_lent_to

	user = user or frappe.session.user
	return set(frappe.get_roles(user)) - roles_lent_to(user)


def has_access(key: str, user: str | None = None, own_only: bool = False, company: str | None = None) -> bool:
	return key in access_list(user, own_only=own_only, company=company)


# ---------------------------------------------------------------- out-of-office delegation


def clear_delegation_cache():
	if hasattr(frappe.local, "anant_delegations"):
		frappe.local.anant_delegations = {}


def delegations_to(user: str) -> list:
	"""Active delegations naming `user` as the person acting, for today, that they accepted."""
	cache = getattr(frappe.local, "anant_delegations", None)
	if cache is None:
		cache = frappe.local.anant_delegations = {}
	if user not in cache:
		day = frappe.utils.today()
		cache[user] = (
			frappe.get_all(
				"Anant Delegation",
				filters={"to_user": user, "active": 1, "status": "Accepted", "from_date": ["<=", day], "to_date": [">=", day]},
				fields=["name", "from_user", "company"],
			)
			if frappe.db.table_exists("Anant Delegation")
			else []
		)
	return cache[user]


def acting_for(key: str, company: str | None = None, user: str | None = None) -> str | None:
	"""The person `user` acts for when the permission is not their own (None when it is their own, or
	when no delegation covers it for this company)."""
	user = user or frappe.session.user
	if key in _own_access(user) or key in NOT_DELEGATED:
		return None
	for row in delegations_to(user):
		if row.company and company and row.company != company:
			continue
		if key in _own_access(row.from_user):
			return row.from_user
	return None


def acting_for_workflow_roles(roles, company: str | None = None, user: str | None = None) -> str | None:
	"""The person `user` covers for (Out of office) who holds one of the workflow roles `roles`,
	when `user` does not hold one themselves. None when they hold one, or no delegation covers it
	for this company."""

	user = user or frappe.session.user
	roles = set(roles or ())
	if not roles or user == "Administrator" or own_roles(user) & roles:
		return None
	for row in delegations_to(user):
		if row.company and company and row.company != company:
			continue
		if own_roles(row.from_user) & roles:
			return row.from_user
	return None


def can_act(key: str, company: str | None = None, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return key in _own_access(user) or bool(acting_for(key, company, user))


def check_delegation(task, *keys: str) -> str | None:
	"""Before a delegate acts on a task: the delegation must cover the task's company, and the
	person they act for must not be on the task either. Returns that person (or None when the
	user has one of them themselves)."""
	from anant.services.team import is_involved

	user = frappe.session.user
	frappe.flags.anant_acting_for = None
	own = _own_access(user)
	if user == "Administrator" or own.intersection(keys):
		return None
	boss = next((b for b in (acting_for(d, task.get("company"), user) for d in keys) if b), None)
	if not boss:
		frappe.throw(
			_("This action requires the permission \"{0}\" for this company.").format(label(keys[0])),
			frappe.PermissionError,
		)
	if is_involved(task, boss):
		frappe.throw(
			_("You are the delegate for {0}, who is assigned to this task. You cannot decide on it.").format(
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
	have an Anant permission other than setting Anant up. Never an administrator role."""
	from anant.constants import CAN_SETUP

	allowed = set()
	workflow = frappe.db.get_value("Workflow", {"document_type": "Task", "is_active": 1}, "name")
	if workflow:
		allowed |= {t.allowed for t in frappe.get_cached_doc("Workflow", workflow).transitions}
	key_roles = access_roles()
	setup_roles = set(key_roles.get(CAN_SETUP, set()))
	for key, roles in key_roles.items():
		if key != CAN_SETUP:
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
			who = username or frappe.session.user
			hidden = getattr(frappe.local, "anant_hidden_roles", None)
			state = getattr(frappe.local, "anant_borrowed_roles", None)
			if hidden and who == hidden[0]:
				out = sorted(set(out) - hidden[1])
			if state:
				me, extra = state
				if who == me:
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
	"""While a delegate acts for `boss` on one task (after check_delegation), the standard workflow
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


@contextmanager
def without_lent_roles():
	"""Inside this block the standard workflow sees the signed-in user without the roles an Out of
	office lends them (roles borrowed for the person they act for, acting_roles, still count), so
	the steps Anant offers are their own or are taken for that person."""
	from anant.services.delegation_roles import roles_lent_to

	user = frappe.session.user
	hide = roles_lent_to(user)
	if not hide:
		yield
		return
	_install_role_hooks()
	before = getattr(frappe.local, "anant_hidden_roles", None)
	frappe.local.anant_hidden_roles = (user, set(hide))
	try:
		yield
	finally:
		frappe.local.anant_hidden_roles = before


@contextmanager
def lent_roles(roles):
	"""The signed-in user has `roles` as well, for this block only: a deadline extension rule's
	higher approver takes the request's workflow steps, whose roles they need not hold. The caller
	has already checked that they may decide."""
	_install_role_hooks()
	before = getattr(frappe.local, "anant_borrowed_roles", None)
	frappe.local.anant_borrowed_roles = (frappe.session.user, set(roles))
	try:
		yield
	finally:
		frappe.local.anant_borrowed_roles = before


def can_act_on(task, key: str, user: str | None = None) -> bool:
	"""Has the permission for this task: their own, or through a delegation that covers the task's
	company from someone who is not on the task."""
	from anant.services.team import is_involved

	user = user or frappe.session.user
	if user == "Administrator" or key in _own_access(user):
		return True
	boss = acting_for(key, task.get("company"), user)
	return bool(boss) and not is_involved(task, boss)


def require_any_access(*keys: str, user: str | None = None):
	"""Throw PermissionError unless the user has at least one of the permissions."""
	held = set(access_list(user))
	if not held.intersection(keys):
		frappe.throw(
			_("This action requires the permission \"{0}\". Contact your Anant administrator.").format(label(keys[0])),
			frappe.PermissionError,
		)


def users_with_access(key: str) -> list[str]:
	roles = access_roles().get(key) or set()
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
	held = set(access_list(user))
	for key, page in HOME_BY_ACCESS:
		if key in held:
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
		frappe.throw(_("You do not have access to the project or company of this task."), frappe.PermissionError)


# ---------------------------------------------------------------- giving permissions


def grant(key: str, role: str) -> bool:
	"""Give `role` the permission behind `key`, the way Role Permission Manager does: a Custom
	DocPerm row (level 0) with that one permission ticked. Nothing else on the row is ticked, so a
	role given "work" on Task does not also get to read every task. Returns False when the role
	already has it."""
	from frappe.permissions import setup_custom_perms

	from anant.install import note_added_perm, note_copied_perms

	check_role_may_have_access(role)
	doctype, ptype = ACCESS_RULES[key]
	clear_cache()
	if role in roles_with(key):
		return False
	note_copied_perms(doctype)
	setup_custom_perms(doctype)
	name = frappe.db.get_value(
		"Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0}
	)
	if name:
		frappe.db.set_value("Custom DocPerm", name, ptype, 1)
	else:
		frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": doctype,
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": role,
				"permlevel": 0,
				ptype: 1,
			}
		).insert(ignore_permissions=True)
		note_added_perm(doctype, role)
	frappe.clear_cache(doctype=doctype)
	clear_cache()
	return True


def revoke(key: str, role: str) -> bool:
	"""Take the permission behind `key` away from `role` (the Custom DocPerm row stays, unticked)."""
	from frappe.permissions import setup_custom_perms

	from anant.install import note_copied_perms

	doctype, ptype = ACCESS_RULES[key]
	clear_cache()
	if role not in roles_with(key):
		return False
	note_copied_perms(doctype)
	setup_custom_perms(doctype)
	frappe.db.set_value("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0}, ptype, 0)
	frappe.clear_cache(doctype=doctype)
	clear_cache()
	return True


def on_permission_change(doc, method=None):
	"""A role permission changed in Role Permission Manager (Custom DocPerm). When it is one of
	Anant's, roles that now have an Anant permission get the Project access they need to move
	their tasks (install.setup_project_access)."""
	clear_cache()
	if doc.parent not in {doctype for doctype, _ptype in ACCESS_RULES.values()}:
		return
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return
	from anant.install import setup_project_access, setup_settings_page_roles

	setup_project_access()
	setup_settings_page_roles()
