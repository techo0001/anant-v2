"""Sites that installed Anant v2 before it worked out of the box: give ERPNext's project roles
their duties, and switch the features on if the Setup Wizard was never finished."""

import frappe

from anant.constants import ERPNEXT_DUTY_ROLES, FEATURES


def execute():
	settings = frappe.get_doc("Anant Settings")
	have = {(r.duty, r.role) for r in settings.duties}
	for duty, roles in ERPNEXT_DUTY_ROLES.items():
		for role in roles:
			if (duty, role) not in have and frappe.db.exists("Role", role):
				settings.append("duties", {"duty": duty, "role": role})
	if not settings.setup_complete:
		for f in FEATURES:
			settings.set(f, 1)
	settings.flags.ignore_permissions = True
	settings.save()
	from anant.services.duties import clear_cache

	clear_cache()
