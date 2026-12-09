"""Sites that installed Anant before the quality and safety manager duties existed: give the new
duties their default roles (where the site has them). Rows an administrator removed from other
duties are not brought back."""

import frappe

from anant.constants import (
	DEFAULT_DUTY_ROLES,
	DUTY_MANAGE_QUALITY,
	DUTY_MANAGE_SAFETY,
	DUTY_REPORTS,
	DUTY_SAFETY,
	ERP_SAFETY_MGR,
	ROLE_QUALITY_MGR,
	ROLE_SAFETY_MGR,
)


def execute():
	from anant.install import ensure_roles

	ensure_roles()
	settings = frappe.get_doc("Anant Settings")
	have = {(r.duty, r.role) for r in settings.duties}
	wanted = [(d, r) for d in (DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY) for r in DEFAULT_DUTY_ROLES[d]]
	wanted += [(DUTY_SAFETY, ERP_SAFETY_MGR), (DUTY_REPORTS, ERP_SAFETY_MGR)]
	wanted += [(DUTY_REPORTS, ROLE_QUALITY_MGR), (DUTY_REPORTS, ROLE_SAFETY_MGR)]
	for duty, role in wanted:
		if (duty, role) not in have and frappe.db.exists("Role", role):
			settings.append("duties", {"duty": duty, "role": role})
	settings.flags.ignore_permissions = True
	settings.save()
	from anant.services.duties import clear_cache

	clear_cache()
