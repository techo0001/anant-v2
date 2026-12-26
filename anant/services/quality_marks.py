"""How a task went, stamped on the task when it is done, so EPS rules (and anything else that reads
Task fields) can use it:

- anant_original_end_date: baseline due date frozen the first time exp_end_date is set;
- anant_first_pass: approved on a review without ever being sent back;
- anant_days_late: days past the due date when it was done;
- anant_days_early: days ahead of the due date when it was done;
- anant_inspections_first_pass: every first inspection (not a re-inspection) passed;
- anant_extension_days_total: total approved deadline extension days on this task;
- anant_owner_hours: working hours spent in owner-controlled stages (In progress, Changes needed);
- anant_wait_hours: working hours spent waiting in review (excluded from owner execution time);
- anant_effort_ratio: actual_time / expected_time when both are positive;
- anant_downstream_unblocked: open dependent tasks fully unblocked when this task reaches Done.

The done marks are worked out when a task reaches Done, cleared when it leaves Done, and otherwise
kept as they were, so nobody sets them by hand. The baseline due date stays frozen once set."""

from datetime import datetime, timedelta

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, to_timedelta, today

from anant.constants import (
	CLOSED_STAGES,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_IN_REVIEW,
)

BASELINE_FIELD = "anant_original_end_date"
MARKS = (
	"anant_first_pass",
	"anant_days_late",
	"anant_inspections_first_pass",
	"anant_days_early",
	"anant_extension_days_total",
	"anant_owner_hours",
	"anant_wait_hours",
	"anant_effort_ratio",
	"anant_downstream_unblocked",
)
INSPECTIONS = ("Anant Quality Inspection", "Anant Safety Inspection")
OWNER_STAGES = (STAGE_IN_PROGRESS, STAGE_CHANGES)
WAIT_STAGES = (STAGE_IN_REVIEW,)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_DAY = (timedelta(hours=9), timedelta(hours=18))
ALL_DAY = timedelta(hours=23)  # a service day this long means "around the clock", not a working day


def freeze_baseline(doc, before=None):
	"""Freeze the task's initial due date in anant_original_end_date the first time exp_end_date
	is set. Subsequent deadline extensions move exp_end_date without altering the baseline."""
	if not frappe.get_meta("Task").has_field(BASELINE_FIELD):
		return
	if not doc.get(BASELINE_FIELD) and doc.get("exp_end_date"):
		doc.set(BASELINE_FIELD, doc.get("exp_end_date"))


def stamp(doc, before, old_stage, new_stage):
	meta = frappe.get_meta("Task")
	fields = [f for f in MARKS if meta.has_field(f)]
	if not fields:
		return
	if new_stage != STAGE_DONE:
		values = dict.fromkeys(fields, 0)
	elif old_stage != STAGE_DONE or doc.is_new():
		values = marks(
			doc.name,
			doc.get("anant_rework_count"),
			doc.get("exp_end_date"),
			doc.get("completed_on"),
			expected_time=doc.get("expected_time"),
			actual_time=doc.get("actual_time"),
			company=doc.get("company"),
		)
	else:
		values = {f: (before.get(f) if before is not None else 0) or 0 for f in fields}
	for f in fields:
		doc.set(f, values.get(f) or 0)


def _holiday_dates(company: str | None, start_date, end_date) -> set:
	"""Holiday dates from the company's default Holiday List within [start_date, end_date]."""
	if not company or not frappe.db.exists("DocType", "Holiday List"):
		return set()
	hl = frappe.db.get_value("Company", company, "default_holiday_list")
	if not hl:
		return set()
	return {
		getdate(d)
		for d in frappe.get_all(
			"Holiday",
			filters={"parent": hl, "holiday_date": ["between", [start_date, end_date]]},
			pluck="holiday_date",
		)
		if d
	}


def _working_hours(company: str | None) -> dict:
	"""Weekday (Monday is 0) -> (start, end) of the working day, from the reviews' Service Level
	Agreement, where administrators set working days and hours. A day it runs around the clock (as
	Anant makes it) counts from 09:00 to 18:00; a day it leaves out is not a working day."""
	from anant.services import sla

	doctype = "Anant Review Round"
	name = (sla.agreement(doctype, company) if company else None) or sla.agreement(doctype)
	rows = (
		frappe.get_all(
			"Service Day",
			filters={"parenttype": "Service Level Agreement", "parent": name},
			fields=["workday", "start_time", "end_time"],
		)
		if name
		else []
	)
	hours = {}
	for r in rows:
		if r.workday not in WEEKDAYS or r.start_time is None or r.end_time is None:
			continue
		start, end = to_timedelta(r.start_time), to_timedelta(r.end_time)
		if end <= start:
			continue
		hours[WEEKDAYS.index(r.workday)] = DEFAULT_DAY if end - start >= ALL_DAY else (start, end)
	return hours or dict.fromkeys(range(7), DEFAULT_DAY)


def _working_seconds(start_ts: datetime, end_ts: datetime, holidays: set, hours: dict) -> float:
	"""Seconds between start_ts and end_ts that fall inside working `hours`, leaving out `holidays`."""
	total = 0.0
	day = datetime(start_ts.year, start_ts.month, start_ts.day)
	while day < end_ts:
		span = hours.get(day.weekday())
		if span and day.date() not in holidays:
			opens, closes = max(start_ts, day + span[0]), min(end_ts, day + span[1])
			total += max((closes - opens).total_seconds(), 0)
		day += timedelta(days=1)
	return total


def _stage_hours(task: str | None, company: str | None = None, now=None) -> tuple[float, float]:
	"""Split working hours across owner-controlled stages vs. review wait stages from the activity
	log, excluding nights and company Holiday List days. Appends a synthetic Done timestamp because stamp()
	runs in validate before on_update logs the closing Stage change row."""
	if not task or not frappe.db.exists("DocType", "Anant Activity"):
		return 0.0, 0.0
	rows = frappe.get_all(
		"Anant Activity",
		filters={"task": task, "activity_type": "Stage change"},
		fields=["on", "to_stage"],
		order_by="`on` asc, creation asc",
	)
	if not rows:
		return 0.0, 0.0
	end_ts = get_datetime(now or now_datetime())
	points = [(get_datetime(r.on), r.to_stage) for r in rows if r.on]
	if not points:
		return 0.0, 0.0
	points.append((end_ts, STAGE_DONE))
	holidays = _holiday_dates(company, points[0][0].date(), end_ts.date())
	hours = _working_hours(company)
	owner_secs = 0.0
	wait_secs = 0.0
	for i in range(len(points) - 1):
		start_ts, stage = points[i]
		next_ts, _ = points[i + 1]
		delta = _working_seconds(start_ts, next_ts, holidays, hours)
		if delta <= 0:
			continue
		if stage in OWNER_STAGES:
			owner_secs += delta
		elif stage in WAIT_STAGES:
			wait_secs += delta
	return round(owner_secs / 3600.0, 2), round(wait_secs / 3600.0, 2)


def on_timesheet_change(doc, method=None):
	"""Refresh anant_effort_ratio on already-Done tasks when a linked Timesheet is submitted or
	cancelled after task completion."""
	if not frappe.get_meta("Task").has_field("anant_effort_ratio"):
		return
	task_names = list({r.task for r in (doc.get("time_logs") or []) if r.get("task")})
	if not task_names:
		return
	for t in frappe.get_all(
		"Task",
		filters={"name": ["in", task_names], "anant_stage": STAGE_DONE},
		fields=["name", "expected_time", "actual_time"],
	):
		ratio = _effort_ratio(t.expected_time, t.actual_time)
		frappe.db.set_value("Task", t.name, "anant_effort_ratio", ratio, update_modified=False)


def _extension_days_total(task: str | None) -> int:
	if not task or not frappe.db.exists("DocType", "Anant Deadline Extension"):
		return 0
	days = frappe.get_all(
		"Anant Deadline Extension",
		filters={"task": task, "status": "Approved"},
		pluck="extra_days",
	)
	return sum(max(cint(d), 0) for d in days)


def _effort_ratio(expected_time, actual_time) -> float:
	exp = flt(expected_time)
	act = flt(actual_time)
	if exp > 0 and act > 0:
		return round(act / exp, 2)
	return 0.0


def _downstream_unblocked(task: str | None) -> int:
	"""Count open dependent tasks that have no other unfinished predecessors once `task` is Done."""
	if not task:
		return 0
	dependents = frappe.get_all(
		"Task Depends On",
		filters={"parenttype": "Task", "task": task},
		pluck="parent",
		distinct=True,
	)
	if not dependents:
		return 0
	open_dependents = frappe.get_all(
		"Task",
		filters={
			"name": ["in", dependents],
			"anant_stage": ["not in", list(CLOSED_STAGES)],
			"status": ["not in", ["Completed", "Cancelled"]],
		},
		pluck="name",
	)
	if not open_dependents:
		return 0
	all_preds = frappe.get_all(
		"Task Depends On",
		filters={"parenttype": "Task", "parent": ["in", open_dependents]},
		fields=["parent", "task"],
	)
	other_pred_names = list({r.task for r in all_preds if r.task and r.task != task})
	unfinished_others = set()
	if other_pred_names:
		unfinished_others = set(
			frappe.get_all(
				"Task",
				filters={
					"name": ["in", other_pred_names],
					"anant_stage": ["not in", list(CLOSED_STAGES)],
					"status": ["not in", ["Completed", "Cancelled"]],
				},
				pluck="name",
			)
		)
	still_blocked = {r.parent for r in all_preds if r.task in unfinished_others}
	return len([d for d in open_dependents if d not in still_blocked])


def marks(
	task: str | None,
	rework_count=0,
	due=None,
	completed_on=None,
	expected_time=0,
	actual_time=0,
	company: str | None = None,
) -> dict:
	decisions = (
		frappe.get_all("Anant Review Round", filters={"task": task}, pluck="decision") if task else []
	)
	first_pass = int(
		any(d == "Approved" for d in decisions)
		and not int(rework_count or 0)
		and not any(d == "Sent back" for d in decisions)
	)
	done_on = getdate(completed_on or today())
	due_date = getdate(due) if due else None
	days_late = max((done_on - due_date).days, 0) if due_date else 0
	days_early = max((due_date - done_on).days, 0) if due_date else 0
	firsts = []
	for doctype in INSPECTIONS:
		if task and frappe.db.exists("DocType", doctype):
			firsts += frappe.get_all(
				doctype,
				filters={
					"task": task,
					"recheck_of": ["is", "not set"],
					"status": ["in", ["Passed", "Failed", "Re-inspected"]],
				},
				pluck="status",
			)
	owner_hours, wait_hours = _stage_hours(task, company=company)
	return {
		"anant_first_pass": first_pass,
		"anant_days_late": days_late,
		"anant_days_early": days_early,
		"anant_inspections_first_pass": int(bool(firsts) and all(s == "Passed" for s in firsts)),
		"anant_extension_days_total": _extension_days_total(task),
		"anant_owner_hours": owner_hours,
		"anant_wait_hours": wait_hours,
		"anant_effort_ratio": _effort_ratio(expected_time, actual_time),
		"anant_downstream_unblocked": _downstream_unblocked(task),
	}
