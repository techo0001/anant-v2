"""Workflow maps made before the behaviour ticks existed: tick Closed (done), Cancelled and Rework
from each row's old stage, and point the Anant Stages board at the workflow's own states. Safe to
run again: rows that already have a tick are left alone."""

import frappe

STAGE_FLAGS = {"Done": "is_closed", "Cancelled": "is_cancelled", "Changes needed": "is_rework"}


def execute():
	if not frappe.db.table_exists("Anant Workflow Map State") or not frappe.db.has_column("Anant Workflow Map State", "is_closed"):
		return
	rows = frappe.get_all(
		"Anant Workflow Map State",
		filters={"parenttype": "Anant Workflow Map", "is_closed": 0, "is_cancelled": 0, "is_rework": 0},
		fields=["name", "stage"],
	)
	for row in rows:
		flag = STAGE_FLAGS.get(row.stage)
		if flag:
			frappe.db.set_value("Anant Workflow Map State", row.name, flag, 1, update_modified=False)
	for name in frappe.get_all("Anant Workflow Map", pluck="name"):
		frappe.clear_document_cache("Anant Workflow Map", name)
	from anant.services.workflows import sync_kanban_board

	sync_kanban_board()
