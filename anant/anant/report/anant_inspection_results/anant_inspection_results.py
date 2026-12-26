"""Inspection points that failed most often, with how quality and safety inspections ended."""

from frappe import _

from anant.anant.report.common import figures, message, percent


def execute(filters=None):
	data = figures(filters)
	rows = data["failing_points"]
	return columns(), rows, message(data), chart(rows), summary(data)


def columns():
	return [
		{"fieldname": "check_point", "label": _("Inspection Point"), "fieldtype": "Data", "width": 320},
		{"fieldname": "failures", "label": _("Failures"), "fieldtype": "Int", "width": 100},
	]


def chart(rows):
	top = rows[:10]
	if not top:
		return None
	return {
		"data": {"labels": [r["check_point"] for r in top], "datasets": [{"name": _("Failures"), "values": [r["failures"] for r in top]}]},
		"type": "bar",
	}


def summary(data):
	out = []
	for kind in ("Quality", "Safety"):
		c = data["checks"].get(kind) or {}
		out += [
			{"value": c.get("Passed", 0), "label": _("{0}: passed").format(_(kind)), "datatype": "Int", "indicator": "Green"},
			{"value": c.get("Failed", 0), "label": _("{0}: failed").format(_(kind)), "datatype": "Int", "indicator": "Red"},
			{"value": c.get("Waived", 0), "label": _("{0}: waived").format(_(kind)), "datatype": "Int", "indicator": "Orange"},
		]
	fp = data["first_pass"]
	out.append(
		{"value": percent(fp["checks_percent"]), "label": _("First-Pass Accepted"), "datatype": "Percent", "indicator": "Blue"}
	)
	return out
