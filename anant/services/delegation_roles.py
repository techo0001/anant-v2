"""Out of office: the stand-in holds every role of the person who is away, for the agreed dates.

When the person named accepts, and from the first day of the period, they get each desk role the
person away has and they do not (Anant Settings, Anant's permissions, ERPNext roles: all of
them). Which roles were given is kept on the delegation, so exactly those come off when the period
ends, when it is ended early, or when the delegation is deleted. A daily job starts periods that
begin later and ends periods that are over.

The roles are written as the same Has Role rows the User form writes. They are not saved through
the User record: a user with a Role Profile has their roles reset to the profile's on every save,
which would drop them. If someone saves the stand-in's User record during the period, the daily
job gives back what that save took away.

Two delegations to the same person can both need a role: it stays until the last one ends.
"""

import frappe
from frappe.utils import getdate, today

DOCTYPE = "Anant Delegation"
# never handed on: the superuser role, and roles everyone or nobody in particular has
NEVER_LENT = {"Administrator", "Guest", "All", "Desk User"}
# why a task is shared with the person acting (Anant Task Share), so it is taken back at the end
SHARE_REASON = "Out of office"


def lendable_roles(user: str) -> set[str]:
	"""The desk roles of `user` that a stand-in can take on."""
	from anant.services.access import own_roles

	desk = set(frappe.get_all("Role", filters={"desk_access": 1, "disabled": 0}, pluck="name"))
	# their own roles: what someone else lent them is not theirs to pass on
	return (own_roles(user) & desk) - NEVER_LENT


def _lent(doc) -> set[str]:
	return {r for r in (doc.get("roles_lent") or "").splitlines() if r}


def _in_period(doc, day=None) -> bool:
	day = getdate(day or today())
	return getdate(doc.from_date) <= day <= getdate(doc.to_date)


def _should_hold(doc) -> bool:
	return bool(doc.active) and doc.status == "Accepted" and _in_period(doc)


def _user_roles(user: str) -> set[str]:
	return set(frappe.get_all("Has Role", filters={"parenttype": "User", "parent": user}, pluck="role"))


def _add(user: str, roles):
	have = _user_roles(user)
	for role in sorted(set(roles) - have):
		frappe.get_doc(
			{"doctype": "Has Role", "parenttype": "User", "parentfield": "roles", "parent": user, "role": role}
		).db_insert()


def _remove(user: str, roles):
	if roles:
		frappe.db.delete("Has Role", {"parenttype": "User", "parent": user, "role": ["in", list(roles)]})


def _clear(user: str):
	from anant.services.access import clear_cache, clear_delegation_cache

	frappe.clear_cache(user=user)
	frappe.local.anant_lent_roles = None
	clear_cache()
	clear_delegation_cache()


def apply(doc):
	"""Give the stand-in the roles they lack, when the delegation should be in force today."""
	if not _should_hold(doc):
		return
	have = _user_roles(doc.to_user) - roles_lent_to(doc.to_user, exclude=doc.name)
	missing = lendable_roles(doc.from_user) - have
	already = _lent(doc)
	given = already | missing
	_add(doc.to_user, given)  # also gives back what a save of their User record took away
	if given != already:
		doc.db_set("roles_lent", "\n".join(sorted(given)) or None, update_modified=False)
	_clear(doc.to_user)
	# tasks now waiting at a review level where the person away acts
	from anant.services.levels import share_with_delegate

	share_with_delegate(doc.from_user, doc.to_user, doc.company, reference=doc)


def release(doc):
	"""Take back the roles this delegation gave, except those another delegation in force still
	gives the same person (that one keeps them, and takes them back when it ends), and the task
	shares it opened."""
	from anant.services.team import release as release_share

	for task in frappe.get_all(
		"Anant Task Share",
		filters={"reason": SHARE_REASON, "reference_doctype": DOCTYPE, "reference_name": doc.name},
		pluck="task",
		distinct=True,
	):
		release_share(task, SHARE_REASON, reference=doc)
	given = _lent(doc)
	if not given:
		return
	keep_for = {}
	for other in frappe.get_all(
		DOCTYPE,
		filters={"to_user": doc.to_user, "name": ["!=", doc.name], "active": 1, "status": "Accepted"},
		fields=["name", "from_user", "from_date", "to_date", "active", "status", "roles_lent"],
	):
		if not _should_hold(other):
			continue
		for role in given & lendable_roles(other.from_user):
			keep_for.setdefault(other.name, set()).add(role)
	kept = set().union(*keep_for.values()) if keep_for else set()
	_remove(doc.to_user, given - kept)
	for name, roles in keep_for.items():
		row = frappe.db.get_value(DOCTYPE, name, "roles_lent") or ""
		frappe.db.set_value(DOCTYPE, name, "roles_lent", "\n".join(sorted(set(row.splitlines()) | roles)), update_modified=False)
	doc.db_set("roles_lent", None, update_modified=False)
	_clear(doc.to_user)


def roles_lent_to(user: str, exclude: str | None = None) -> set[str]:
	"""Roles `user` holds today only because they stand in for someone (so Anant can tell them
	from their own roles, and keep marking what they do as acting for that person)."""
	cache = getattr(frappe.local, "anant_lent_roles", None)
	if cache is None:
		cache = frappe.local.anant_lent_roles = {}
	key = (user, exclude)
	if key not in cache:
		if not frappe.db.table_exists(DOCTYPE) or not frappe.db.has_column(DOCTYPE, "roles_lent"):
			cache[key] = set()
		else:
			rows = frappe.get_all(
				DOCTYPE,
				filters={"to_user": user, "roles_lent": ["is", "set"], "name": ["!=", exclude or ""]},
				pluck="roles_lent",
			)
			cache[key] = {r for row in rows for r in (row or "").splitlines() if r}
	return cache[key]


def sync(doc):
	"""Make the stand-in's roles match the delegation as it stands now."""
	if _should_hold(doc):
		apply(doc)
	else:
		release(doc)


def daily():
	"""Start periods that begin today and end those that are over (or were ended or declined)."""
	day = today()
	for name in frappe.get_all(
		DOCTYPE,
		filters={"active": 1, "status": "Accepted", "from_date": ["<=", day], "to_date": [">=", day]},
		pluck="name",
	):
		apply(frappe.get_doc(DOCTYPE, name))
	shared = set(
		frappe.get_all(
			"Anant Task Share", filters={"reason": SHARE_REASON, "reference_doctype": DOCTYPE}, pluck="reference_name", distinct=True
		)
	)
	for name in set(frappe.get_all(DOCTYPE, filters={"roles_lent": ["is", "set"]}, pluck="name")) | shared:
		if not frappe.db.exists(DOCTYPE, name):
			continue
		doc = frappe.get_doc(DOCTYPE, name)
		if not _should_hold(doc):
			release(doc)
