"""Two new duties: "Assign task users" (pick the Task Owner and collaborators) and "Nominate hand
over". Sites that had Anant before get them for the roles that decide on reviews today, so
project managers keep what they could do. Administrators can map them to any role afterwards."""

import frappe

from anant.constants import DEFAULT_DUTY_ROLES, DUTY_ASSIGN, DUTY_DECIDE, DUTY_HANDOVER


def execute():
	settings = frappe.get_doc("Anant Settings")
	have = {(r.duty, r.role) for r in settings.duties}
	deciders = {r.role for r in settings.duties if r.duty == DUTY_DECIDE}
	for duty in (DUTY_ASSIGN, DUTY_HANDOVER):
		for role in sorted(deciders | set(DEFAULT_DUTY_ROLES[duty])):
			if (duty, role) not in have and frappe.db.exists("Role", role):
				settings.append("duties", {"duty": duty, "role": role})
	settings.flags.ignore_permissions = True
	settings.save()
	from anant.services.duties import clear_cache

	clear_cache()
