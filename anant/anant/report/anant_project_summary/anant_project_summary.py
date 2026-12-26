"""One line per project: open, done and late tasks, how often work was sent back and the average
number of review rounds."""

from frappe import _

from anant.anant.report.common import figures, message


def execute(filters=None):
	data = figures(filters)
	rows = data["by_project"]
	return columns(), rows, message(data), chart(rows), summary(rows)


def columns():
	return [
		{"fieldname": "project", "label": _("Project"), "fieldtype": "Data", "width": 200},
		{"fieldname": "open", "label": _("Open"), "fieldtype": "Int", "width": 90},
		{"fieldname": "done", "label": _("Completed"), "fieldtype": "Int", "width": 90},
		{"fieldname": "overdue", "label": _("Overdue"), "fieldtype": "Int", "width": 90},
		{"fieldname": "reworks", "label": _("Returned for Amendment"), "fieldtype": "Int", "width": 100},
		{"fieldname": "reviewed", "label": _("Reviewed Tasks"), "fieldtype": "Int", "width": 120},
		{"fieldname": "avg_rounds", "label": _("Average Review Rounds"), "fieldtype": "Float", "precision": 2, "width": 160},
	]


def chart(rows):
	top = sorted((r for r in rows if r["reworks"]), key=lambda r: -r["reworks"])[:10]
	if not top:
		return None
	return {
		"data": {
			"labels": [r["project"] for r in top],
			"datasets": [{"name": _("Returned for Amendment"), "values": [r["reworks"] for r in top]}],
		},
		"type": "bar",
	}


def summary(rows):
	late = sum(r["overdue"] for r in rows)
	return [
		{"value": len(rows), "label": _("Projects"), "datatype": "Int", "indicator": "Blue"},
		{"value": sum(r["open"] for r in rows), "label": _("Open Tasks"), "datatype": "Int", "indicator": "Blue"},
		{"value": late, "label": _("Overdue Tasks"), "datatype": "Int", "indicator": "Red" if late else "Green"},
		{"value": sum(r["reworks"] for r in rows), "label": _("Returned for Amendment"), "datatype": "Int", "indicator": "Orange"},
	]
