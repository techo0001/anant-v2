"""How a task went, stamped on the task when it is done, so EPS rules (and anything else that reads
Task fields) can use it:

- anant_first_pass: approved on a review without ever being sent back;
- anant_days_late: days past the due date when it was done;
- anant_inspections_first_pass: every first inspection (not a re-inspection) passed.

The marks are worked out when a task reaches Done, cleared when it leaves Done, and otherwise kept
as they were, so nobody sets them by hand."""

import frappe
from frappe.utils import getdate, today

from anant.constants import STAGE_DONE

MARKS = ("anant_first_pass", "anant_days_late", "anant_inspections_first_pass")
INSPECTIONS = ("Anant Quality Inspection", "Anant Safety Inspection")


def stamp(doc, before, old_stage, new_stage):
	meta = frappe.get_meta("Task")
	fields = [f for f in MARKS if meta.has_field(f)]
	if not fields:
		return
	if new_stage != STAGE_DONE:
		values = dict.fromkeys(fields, 0)
	elif old_stage != STAGE_DONE or doc.is_new():
		values = marks(doc.name, doc.get("anant_rework_count"), doc.get("exp_end_date"), doc.get("completed_on"))
	else:
		values = {f: (before.get(f) if before is not None else 0) or 0 for f in fields}
	for f in fields:
		doc.set(f, values.get(f) or 0)


def marks(task: str | None, rework_count=0, due=None, completed_on=None) -> dict:
	decisions = (
		frappe.get_all("Anant Review Round", filters={"task": task}, pluck="decision") if task else []
	)
	first_pass = int(
		any(d == "Approved" for d in decisions)
		and not int(rework_count or 0)
		and not any(d == "Sent back" for d in decisions)
	)
	done_on = getdate(completed_on or today())
	days_late = max((done_on - getdate(due)).days, 0) if due else 0
	firsts = []
	for doctype in INSPECTIONS:
		if task and frappe.db.exists("DocType", doctype):
			firsts += frappe.get_all(
				doctype,
				filters={"task": task, "recheck_of": ["is", "not set"], "status": ["in", ["Passed", "Failed", "Re-inspected"]]},
				pluck="status",
			)
	return {
		"anant_first_pass": first_pass,
		"anant_days_late": days_late,
		"anant_inspections_first_pass": int(bool(firsts) and all(s == "Passed" for s in firsts)),
	}
