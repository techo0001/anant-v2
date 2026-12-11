"""Small helpers around Anant Settings and Anant Company Settings."""

import frappe
from frappe import _

from anant.constants import FEATURES


def get_settings():
	return frappe.get_cached_doc("Anant Settings")


def feature_on(fieldname: str) -> bool:
	return bool(frappe.db.get_single_value("Anant Settings", fieldname))


def require_feature(fieldname: str, label: str):
	if not feature_on(fieldname):
		frappe.throw(_("{0} is switched off in Anant Settings.").format(_(label)), frappe.PermissionError)


# The feature switch behind each part of Anant, and the name people see (one list, in constants).
FEATURE_LABELS = FEATURES
CHECK_FEATURE = {"Quality": "enable_quality_checks", "Safety": "enable_safety_checks"}


def requires_feature(fieldname: str):
	"""Decorator for API endpoints: a switched-off feature refuses its endpoints too, not only its
	buttons (audit F-23)."""
	from functools import wraps

	def decorate(fn):
		@wraps(fn)
		def wrapper(*args, **kwargs):
			require_feature(fieldname, FEATURE_LABELS[fieldname])
			return fn(*args, **kwargs)

		return wrapper

	return decorate


def require_check_feature(kind: str):
	"""Quality or Safety: refuse when that kind of inspection is switched off."""
	field = CHECK_FEATURE.get(kind)
	if field:
		require_feature(field, FEATURE_LABELS[field])


def company_settings(company: str | None):
	if company and frappe.db.exists("Anant Company Settings", company):
		return frappe.get_cached_doc("Anant Company Settings", company)
	return None
