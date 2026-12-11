"""Anant administrators and System Managers decide on reviews and approve requests by default, as
new sites now get on install. Sites that had Anant before get the two roles added to the duty; any
other mapping an administrator made is kept. They can take them off again in Anant Setup > Duties."""

import frappe

from anant.constants import DUTY_DECIDE, ROLE_ADMIN


def execute():
	settings = frappe.get_doc("Anant Settings")
	if not settings.duties:
		return  # not set up yet: install fills the defaults
	have = {(r.duty, r.role) for r in settings.duties}
	added = False
	for role in (ROLE_ADMIN, "System Manager"):
		if (DUTY_DECIDE, role) not in have and frappe.db.exists("Role", role):
			settings.append("duties", {"duty": DUTY_DECIDE, "role": role})
			added = True
	if not added:
		return
	settings.flags.ignore_permissions = True
	settings.save()  # on_update clears the duty cache and gives the Team Board and Approvals the roles
