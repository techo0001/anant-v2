"""Techo Solar's task sync was already running before Anant had a switch for it: record the new
switch as on, so nothing changes until someone turns it off."""

import frappe


def execute():
	if not frappe.db.sql(
		"select 1 from tabSingles where doctype='Anant Settings' and field='sync_techo_solar'"
	):
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", 1)
