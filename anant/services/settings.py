"""Small helpers around Anant Settings and Anant Company Settings."""

import frappe
from frappe import _


def get_settings():
	return frappe.get_cached_doc("Anant Settings")


def feature_on(fieldname: str) -> bool:
	return bool(frappe.db.get_single_value("Anant Settings", fieldname))


def require_feature(fieldname: str, label: str):
	if not feature_on(fieldname):
		frappe.throw(_("{0} is switched off in Anant Settings.").format(_(label)))


def company_settings(company: str | None):
	if company and frappe.db.exists("Anant Company Settings", company):
		return frappe.get_cached_doc("Anant Company Settings", company)
	return None
