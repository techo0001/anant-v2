"""One line per task: its state, how late it is, how many review rounds it took, whether it was
approved first time and how its first inspections went."""

import frappe
from frappe import _

from anant.anant.report.common import figures, message, percent

SHOW = {
	"Done": lambda r: r["done"],
	"Late": lambda r: r["late"],
	"Reviewed": lambda r: r["reviewed"],
	"With inspections": lambda r: r["first_inspections"] > 0,
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = figures(filters)
	rows = data["task_rows"]
	test = SHOW.get(filters.show)
	if test:
		rows = [r for r in rows if test(r)]
	return columns(), [row(r) for r in rows], message(data), chart(data), summary(data, rows if test else None)


def columns():
	return [
		{"fieldname": "task", "label": _("Task"), "fieldtype": "Link", "options": "Task", "width": 120},
		{"fieldname": "subject", "label": _("Subject"), "fieldtype": "Data", "width": 220},
		{"fieldname": "project", "label": _("Project"), "fieldtype": "Link", "options": "Project", "width": 140},
		{"fieldname": "owner_name", "label": _("Task Owner"), "fieldtype": "Data", "width": 140},
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 130},
		{"fieldname": "exp_end_date", "label": _("Due Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "days_late", "label": _("Days Overdue"), "fieldtype": "Int", "width": 90},
		{"fieldname": "rounds", "label": _("Review Rounds"), "fieldtype": "Int", "width": 110},
		{"fieldname": "rework", "label": _("Returned for Amendment"), "fieldtype": "Int", "width": 90},
		{"fieldname": "first_pass", "label": _("First-Pass Approved"), "fieldtype": "Check", "width": 140},
		{"fieldname": "first_inspections", "label": _("First Inspections"), "fieldtype": "Int", "width": 120},
		{"fieldname": "first_inspections_passed", "label": _("First-Pass Accepted"), "fieldtype": "Int", "width": 120},
		{"fieldname": "done", "label": _("Completed"), "fieldtype": "Check", "width": 70},
	]


def row(r):
	return {
		"task": r["name"],
		"subject": r["subject"],
		"project": r["project"],
		"owner_name": r["owner_name"],
		"state": _(r["display_state"] or r["anant_stage"] or ""),
		"exp_end_date": r["exp_end_date"],
		"days_late": r["days_late"],
		"rounds": r["rounds"],
		"rework": r["rework"],
		"first_pass": int(bool(r["first_pass"])),
		"first_inspections": r["first_inspections"],
		"first_inspections_passed": r["first_inspections_passed"],
		"done": int(bool(r["done"])),
	}


def chart(data):
	counts = data["state_counts"] or data["stage_counts"]
	labels = [name for name, n in counts.items() if n]
	if not labels:
		return None
	return {
		"data": {"labels": [_(n) for n in labels], "datasets": [{"name": _("Tasks"), "values": [counts[n] for n in labels]}]},
		"type": "bar",
	}


def summary(data, shown=None):
	"""Cards for every task in the filters. With Show set, a first card counts the tasks shown, so the
	totals beside it are not mistaken for the list's."""
	rows = data["task_rows"]
	fp = data["first_pass"]
	late = sum(1 for r in rows if r["late"])
	cards = []
	if shown is not None:
		cards.append({"value": len(shown), "label": _("Displayed"), "datatype": "Int", "indicator": "Orange"})
	return cards + [
		{"value": data["total"], "label": _("All Tasks") if shown is not None else _("Tasks"), "datatype": "Int", "indicator": "Blue"},
		{"value": sum(1 for r in rows if r["done"]), "label": _("Completed"), "datatype": "Int", "indicator": "Green"},
		{"value": late, "label": _("Overdue"), "datatype": "Int", "indicator": "Red" if late else "Green"},
		{"value": percent(fp["percent"]), "label": _("First-Pass Yield (Reviews)"), "datatype": "Percent", "indicator": "Blue"},
		{
			"value": percent(fp["checks_percent"]),
			"label": _("First-Pass Yield (Inspections)"),
			"datatype": "Percent",
			"indicator": "Blue",
		},
	]
