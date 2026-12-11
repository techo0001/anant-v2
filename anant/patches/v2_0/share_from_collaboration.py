"""Remember who gave each collaborator their share of the work, from the collaboration requests they
accepted, so the share goes back to that person if the collaborator leaves the task."""

import frappe


def execute():
	frappe.reload_doc("anant", "doctype", "anant_task_member")
	from anant.services.team import backfill_share_from

	backfill_share_from()
