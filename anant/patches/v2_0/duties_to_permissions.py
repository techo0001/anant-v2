"""Anant duties are role permissions now. Each row of the old Duties table (kept by stash_duties
before the sync) becomes the matching permission in Role Permission Manager, given to the same
role, so everyone keeps exactly what they could do. Anant's own new permission types ("decide",
"review", "inspect", "manage", "work", "assign_users", "nominate") come with default roles in the
doctype files; a role the site had taken that duty away from loses it again here, so nobody gains
anything. Standard permissions (write on Anant Settings, report on Anant Activity) are left as
the site has them. The empty Anant Duty Role doctype goes."""

import frappe
import frappe.permissions

from anant.patches.v2_0.stash_duties import STASH_KEY


def execute():
	from anant.constants import ACCESS_KEYS, ACCESS_RULES
	from anant.install import setup_project_access
	from anant.services.access import grant, revoke, role_may_have_access, roles_with

	raw = frappe.db.get_default(STASH_KEY)
	if raw:
		had: dict[str, set[str]] = {}
		for key, role in frappe.parse_json(raw) or []:
			had.setdefault(key, set()).add(role)
			if frappe.db.exists("Role", role) and role_may_have_access(role):
				grant(key, role)
		standard = frappe.permissions.std_rights
		for key in ACCESS_KEYS:
			if ACCESS_RULES[key][1] in standard:
				continue
			for role in roles_with(key) - had.get(key, set()):
				revoke(key, role)
		setup_project_access()
		frappe.db.set_default(STASH_KEY, None)
	if frappe.db.exists("DocType", "Anant Duty Role"):
		frappe.delete_doc("DocType", "Anant Duty Role", ignore_missing=True, force=True)
	frappe.clear_cache()
