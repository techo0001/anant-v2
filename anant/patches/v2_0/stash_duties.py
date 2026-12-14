"""Before the doctypes sync: keep a copy of the old Duties table (Anant Settings > Duties, the
Anant Duty Role rows), so duties_to_permissions can turn each row into a role permission after
the sync."""

import frappe

STASH_KEY = "anant_duty_stash"

# old duty label -> access key
DUTY_KEYS = {
	"Manage Anant setup": "setup",
	"Decide on reviews and approve requests": "decide",
	"Review submitted work": "review",
	"Carry out quality inspections": "inspect_quality",
	"Carry out safety inspections": "inspect_safety",
	"Carry out quality checks": "inspect_quality",
	"Carry out safety checks": "inspect_safety",
	"Work on tasks": "work",
	"View reports": "reports",
	"Manage quality inspections": "manage_quality",
	"Manage safety inspections": "manage_safety",
	"Manage quality checks": "manage_quality",
	"Manage safety checks": "manage_safety",
	"Assign task users": "assign",
	"Nominate hand over": "handover",
}


def execute():
	if not frappe.db.table_exists("Anant Duty Role"):
		return
	rows = frappe.db.sql(
		"select `duty`, `role` from `tabAnant Duty Role` where `parent` = 'Anant Settings'", as_dict=True
	)
	stash = sorted({(DUTY_KEYS[r.duty], r.role) for r in rows if r.duty in DUTY_KEYS and r.role})
	frappe.db.set_default(STASH_KEY, frappe.as_json(stash))
