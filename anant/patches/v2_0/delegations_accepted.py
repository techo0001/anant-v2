"""Out of office delegations now wait for the person named to accept. Delegations made before
that were in force without an answer, so they are marked accepted: nothing that worked before
the upgrade stops working."""

import frappe


def execute():
	if not frappe.db.has_column("Anant Delegation", "status"):
		return
	frappe.db.sql("update `tabAnant Delegation` set status = 'Accepted' where ifnull(status, '') != 'Declined'")
