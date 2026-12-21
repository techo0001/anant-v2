"""Shared by Anant's Script Reports: the figures for the filters, and a note when the period has
more tasks than one report reads."""

import frappe
from frappe import _


def figures(filters) -> dict:
	from anant.api.home import reports

	f = frappe._dict(filters or {})
	return reports(project=f.project, from_date=f.from_date, to_date=f.to_date, company=f.company)


def message(data: dict) -> str | None:
	if data.get("truncated"):
		return _("Only the newest {0} tasks are counted. Pick a company, project or shorter period to see all.").format(
			data["limit"]
		)
	return None


def percent(value) -> float:
	return value if value is not None else 0
