"""Service levels and the morning summary move to the standard tools.

The hours each company had in Anant Company Settings become Service Level Agreements (one per kind
of waiting record, plus one per company whose hours differed), and the hourly alert becomes a
Notification on the agreement failing. Companies that had the morning summary on get the two task
reminder Notifications (due today, late) switched on for their tasks."""

import frappe

KINDS = {"review": "review_sla_hours", "approval": "approval_sla_hours", "check": "check_sla_hours"}


def execute():
	from anant.services import sla

	table = "Anant Company Settings"
	company_hours, digest = {}, []
	if frappe.db.table_exists(table):
		columns = set(frappe.db.get_table_columns(table))
		fields = ["company"] + [c for c in (*KINDS.values(), "enable_morning_digest") if c in columns]
		for row in frappe.db.sql(f"select {', '.join(f'`{f}`' for f in fields)} from `tab{table}`", as_dict=True):  # nosec
			company_hours[row.company] = {kind: row.get(col) for kind, col in KINDS.items() if row.get(col)}
			if row.get("enable_morning_digest"):
				digest.append(row.company)
	sla.setup_service_levels(company_hours)
	sla.setup_task_reminders(digest or None, enabled=bool(digest))
