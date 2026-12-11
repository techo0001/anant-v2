"""Audit F-06: Guest, All, Desk User and roles without desk access can no longer hold Anant duties.
Remove any such rows from the Duties table, and the Project permission rows Anant added for them."""

import frappe

from anant.install import ADDED_PERMS_KEY, _added_perms
from anant.services.duties import clear_cache, role_may_hold_duties


def execute():
	rows = frappe.get_all(
		"Anant Duty Role",
		filters={"parenttype": "Anant Settings", "parent": "Anant Settings"},
		fields=["name", "role"],
	)
	bad = {r.role for r in rows if not role_may_hold_duties(r.role)}
	for r in rows:
		if r.role in bad:
			frappe.db.delete("Anant Duty Role", {"name": r.name})
	added = _added_perms()
	keep = []
	for doctype, role in added:
		if doctype == "Project" and not role_may_hold_duties(role):
			frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": role})
			frappe.clear_cache(doctype=doctype)
		else:
			keep.append([doctype, role])
	if keep != added:
		frappe.db.set_default(ADDED_PERMS_KEY, frappe.as_json(keep))
	clear_cache()
