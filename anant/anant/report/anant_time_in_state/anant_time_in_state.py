"""Average time a task spends in each workflow state (or each stage when no workflow is in use),
from the stage changes in the Anant Activity log. Only finished stays are counted."""

from frappe import _

from anant.anant.report.common import figures, message


def execute(filters=None):
	data = figures(filters)
	times = data["state_cycle_time"] or data["cycle_time"]
	rows = [
		{"state": _(name), "avg_hours": t["avg_hours"], "avg_days": round(t["avg_hours"] / 24, 1), "stays": t["stays"]}
		for name, t in times.items()
	]
	return columns(), rows, message(data), chart(rows)


def columns():
	return [
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 200},
		{"fieldname": "avg_hours", "label": _("Average hours"), "fieldtype": "Float", "precision": 1, "width": 130},
		{"fieldname": "avg_days", "label": _("Average days"), "fieldtype": "Float", "precision": 1, "width": 130},
		{"fieldname": "stays", "label": _("Stays counted"), "fieldtype": "Int", "width": 120},
	]


def chart(rows):
	if not rows:
		return None
	return {
		"data": {"labels": [r["state"] for r in rows], "datasets": [{"name": _("Average hours"), "values": [r["avg_hours"] for r in rows]}]},
		"type": "bar",
	}
