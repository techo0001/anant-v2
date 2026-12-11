"""Audit F-08: sites installed before Anant kept track of it. Where Project or Quality Action has
Custom DocPerm rows that are exactly the standard rows plus Anant's own, Anant's install made the
copy: remember it, so uninstall gives those doctypes their standard rows back."""

import frappe

from anant.install import (
	ANANT_ROLES,
	COPIED_PERMS_KEY,
	PERM_COLUMNS,
	_added_perms,
	_copied_perms,
	_perm_rows,
)


def execute():
	added = {tuple(x) for x in _added_perms()}
	copied = _copied_perms()
	for doctype in ("Project", "Quality Action"):
		if doctype in copied or not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue
		anant_roles = set(ANANT_ROLES) | {role for dt, role in added if dt == doctype}
		others = {r for r in _perm_rows(doctype, "Custom DocPerm") if r[PERM_COLUMNS.index("role")] not in anant_roles}
		standard = {r for r in _perm_rows(doctype, "DocPerm") if r[PERM_COLUMNS.index("role")] not in anant_roles}
		if others == standard:
			copied.append(doctype)
	frappe.db.set_default(COPIED_PERMS_KEY, frappe.as_json(copied))

