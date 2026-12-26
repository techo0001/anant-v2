"""Anant Rules: limits that administrators set on Anant actions, in Anant Rule records instead of code.

A rule governs one feature (Deadline Extension, Hand Over, Leave a Task, Collaboration, Out of
Office, Review, Inspection). For each feature, the first enabled rule that matches the record
(lowest Priority first; Company, Project, Task Priority, Inspection Type and Condition left blank
match everything) applies. Each row of its Limits table is one limit with its own "If not met":

- Block: the action is refused, with a one-line reason.
- Require approval: the request goes to a project manager for approval even when it would not
  otherwise need one (Hand Over, Leave a Task, Collaboration).
- Refer to higher approver: the request is decided by people with the rule's Higher Approver Role
  instead of the usual approval steps (Deadline Extension).

The checks run on the server, in the same code path as the action, so a hidden button or a direct
API call cannot get round them.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate, now_datetime, time_diff_in_hours, today

DOCTYPE = "Anant Rule"

DEADLINE_EXTENSION = "Deadline Extension"
HAND_OVER = "Hand Over"
LEAVE = "Leave a Task"
COLLABORATION = "Collaboration"
OUT_OF_OFFICE = "Out of Office"
REVIEW = "Review"
INSPECTION = "Inspection"
FEATURES = (DEADLINE_EXTENSION, HAND_OVER, LEAVE, COLLABORATION, OUT_OF_OFFICE, REVIEW, INSPECTION)

BLOCK = "Block"
APPROVAL = "Require approval"
REFER = "Refer to higher approver"

NUMBER, SWITCH = "number", "switch"

# limit -> (kind, features). The labels are stored on the rule rows, so renaming one needs a patch.
LIMITS = {
	"Maximum days per request": (NUMBER, (DEADLINE_EXTENSION,)),
	"Maximum extensions per task": (NUMBER, (DEADLINE_EXTENSION,)),
	"Minimum notice before due date (days)": (NUMBER, (DEADLINE_EXTENSION, HAND_OVER, LEAVE)),
	"Evidence required": (SWITCH, (DEADLINE_EXTENSION,)),
	"Restricted to the Task Owner": (SWITCH, (DEADLINE_EXTENSION,)),
	"Maximum hand overs per task": (NUMBER, (HAND_OVER,)),
	"Hand over instructions required": (SWITCH, (HAND_OVER,)),
	"Supporting documents required": (SWITCH, (HAND_OVER,)),
	"Not allowed while under review": (SWITCH, (HAND_OVER, LEAVE, COLLABORATION)),
	"Not allowed for the Task Owner": (SWITCH, (LEAVE,)),
	"Maximum requests per person in 30 days": (NUMBER, (LEAVE, COLLABORATION)),
	"Maximum collaborators per task": (NUMBER, (COLLABORATION,)),
	"Maximum share offered per request (%)": (NUMBER, (COLLABORATION,)),
	"Maximum days per period": (NUMBER, (OUT_OF_OFFICE,)),
	"Minimum notice before start (days)": (NUMBER, (OUT_OF_OFFICE,)),
	"Maximum days per calendar year": (NUMBER, (OUT_OF_OFFICE,)),
	"Reason required": (SWITCH, (OUT_OF_OFFICE,)),
	"Stand-in must belong to the same company": (SWITCH, (OUT_OF_OFFICE,)),
	"Maximum review rounds per task": (NUMBER, (REVIEW,)),
	"Minimum hours between submissions": (NUMBER, (REVIEW,)),
	"Attachment required to submit": (SWITCH, (REVIEW,)),
	"Notes required on a failed inspection": (SWITCH, (INSPECTION,)),
	"Photo required on failed points": (SWITCH, (INSPECTION,)),
	"Maximum re-inspections": (NUMBER, (INSPECTION,)),
	"Maximum postponement (days)": (NUMBER, (INSPECTION,)),
	"Waiver not allowed": (SWITCH, (INSPECTION,)),
}

# what "If not met" may do for each feature
ACTIONS = {
	DEADLINE_EXTENSION: (BLOCK, REFER),
	HAND_OVER: (BLOCK, APPROVAL),
	LEAVE: (BLOCK, APPROVAL),
	COLLABORATION: (BLOCK, APPROVAL),
	OUT_OF_OFFICE: (BLOCK,),
	REVIEW: (BLOCK,),
	INSPECTION: (BLOCK,),
}


def catalogue() -> dict:
	"""For the Anant Rule form: the limits and actions each feature offers."""
	return {
		feature: {
			"limits": [{"limit": k, "kind": kind} for k, (kind, features) in LIMITS.items() if feature in features],
			"actions": list(ACTIONS[feature]),
		}
		for feature in FEATURES
	}


# ---------------------------------------------------------------- finding the rule


def rule_for(feature: str, task=None, doc=None, company: str | None = None, inspection_type: str | None = None):
	"""The rule that applies, or None. `task` for task features; `doc` (an Out of Office) otherwise."""
	if not frappe.db.table_exists(DOCTYPE):
		return None
	record = task if task is not None else doc
	company = company or (record.get("company") if record is not None else None)
	for row in frappe.get_all(
		DOCTYPE,
		filters={"enabled": 1, "feature": feature},
		fields=["name", "company", "project", "task_priority", "inspection_type", "condition"],
		order_by="sort_order asc, name asc",
	):
		if row.company and row.company != company:
			continue
		if row.project and (task is None or row.project != task.get("project")):
			continue
		if row.task_priority and (task is None or row.task_priority != task.get("priority")):
			continue
		if row.inspection_type and row.inspection_type != inspection_type:
			continue
		if row.condition and not _condition_holds(row, record):
			continue
		return frappe.get_cached_doc(DOCTYPE, row.name)
	return None


def _condition_holds(row, record) -> bool:
	"""The rule's condition against the record's fields (`priority != "Urgent"` or `doc.priority`).
	A condition that cannot be read does not match, and is logged."""
	if record is None:
		return False
	values = record.as_dict() if hasattr(record, "as_dict") else dict(record)
	try:
		return bool(frappe.safe_eval(row.condition.strip(), None, {**values, "doc": frappe._dict(values)}))
	except Exception:
		frappe.log_error(title=f"Anant: rule {row.name} has a condition that cannot be read")
		return False


def limits(rule) -> dict:
	"""{limit: row} of a rule (an empty dict for no rule)."""
	return {r.limit: r for r in (rule.get("limits") or [])} if rule else {}


def value(rule, limit: str) -> float:
	row = limits(rule).get(limit)
	return flt(row.value) if row else 0


def has(rule, limit: str) -> bool:
	return limit in limits(rule)


class Outcome:
	"""The breaches of one request, split by what the rule says to do about them."""

	def __init__(self, rule):
		self.rule = rule
		self.refer: list[str] = []
		self.approval: list[str] = []

	@property
	def escalated(self) -> list[str]:
		return self.refer + self.approval

	def summary(self) -> str:
		return "; ".join(self.escalated)


def judge(feature: str, rule, breaches: list[tuple[str, str]]) -> Outcome:
	"""Apply each breached limit's "If not met". Blocks are refused together, in one line."""
	out = Outcome(rule)
	blocked = []
	for limit, message in breaches:
		row = limits(rule).get(limit)
		action = row.if_not_met if row else BLOCK
		if action not in ACTIONS.get(feature, (BLOCK,)):
			action = BLOCK
		if action == REFER and not rule.get("higher_approver_role"):
			action = BLOCK
		{BLOCK: blocked, REFER: out.refer, APPROVAL: out.approval}[action].append(message)
	if blocked:
		frappe.throw(_("{0} not allowed: {1}.").format(_(feature), "; ".join(blocked)), title=_("Rule {0}").format(rule.name))
	return out


def _number(rule, limit: str) -> int:
	return cint(value(rule, limit))


def _days_to_due(task) -> int | None:
	if not task.get("exp_end_date"):
		return None
	return date_diff(getdate(task.exp_end_date), getdate(today()))


def _notice(rule, task, breaches):
	need = _number(rule, "Minimum notice before due date (days)")
	left = _days_to_due(task)
	if need and left is not None and left < need:
		breaches.append(
			("Minimum notice before due date (days)", _("{0} days before the due date, minimum {1}").format(max(left, 0), need))
		)


def _under_review(rule, task, breaches):
	if has(rule, "Not allowed while under review"):
		from anant.services.reviews import open_round

		if open_round(task.name):
			breaches.append(("Not allowed while under review", _("the task is under review")))


def _since(days: int = 30):
	return add_days(now_datetime(), -days)


# ---------------------------------------------------------------- deadline extension


def extension_count(task_name: str) -> int:
	return frappe.db.count("Anant Deadline Extension", {"task": task_name, "status": "Approved"})


def check_extension(task, user: str, extra_days: int, evidence: str | None) -> Outcome | None:
	rule = rule_for(DEADLINE_EXTENSION, task)
	if not rule:
		return None
	from anant.services.team import task_owner

	breaches = []
	if has(rule, "Restricted to the Task Owner") and task_owner(task) != user:
		breaches.append(("Restricted to the Task Owner", _("only the Task Owner can request it")))
	if has(rule, "Evidence required") and not (evidence or "").strip():
		breaches.append(("Evidence required", _("evidence is required")))
	most = _number(rule, "Maximum days per request")
	if most and extra_days > most:
		breaches.append(("Maximum days per request", _("{0} days requested, maximum {1}").format(extra_days, most)))
	most = _number(rule, "Maximum extensions per task")
	used = extension_count(task.name)
	if most and used >= most:
		breaches.append(("Maximum extensions per task", _("{0} extensions already granted, maximum {1}").format(used, most)))
	_notice(rule, task, breaches)
	return judge(DEADLINE_EXTENSION, rule, breaches)


# ---------------------------------------------------------------- hand over and leave a task


def check_handover(task, instructions: str | None, files: list | None) -> Outcome | None:
	rule = rule_for(HAND_OVER, task)
	if not rule:
		return None
	breaches = []
	most = _number(rule, "Maximum hand overs per task")
	done = frappe.db.count("Anant Handover", {"task": task.name, "handover_type": "Hand over", "status": "Done"})
	if most and done >= most:
		breaches.append(("Maximum hand overs per task", _("{0} handovers already completed, maximum {1}").format(done, most)))
	if has(rule, "Hand over instructions required") and not (instructions or "").strip():
		breaches.append(("Hand over instructions required", _("handover instructions are required")))
	if has(rule, "Supporting documents required") and not files:
		breaches.append(("Supporting documents required", _("supporting documents are required")))
	_notice(rule, task, breaches)
	_under_review(rule, task, breaches)
	return judge(HAND_OVER, rule, breaches)


def check_leave(task, user: str) -> Outcome | None:
	rule = rule_for(LEAVE, task)
	if not rule:
		return None
	from anant.services.team import task_owner

	breaches = []
	if has(rule, "Not allowed for the Task Owner") and task_owner(task) == user:
		breaches.append(("Not allowed for the Task Owner", _("the Task Owner cannot exit the task")))
	most = _number(rule, "Maximum requests per person in 30 days")
	if most:
		used = frappe.db.count(
			"Anant Handover",
			{"from_user": user, "handover_type": "Leave this task", "status": ["!=", "Withdrawn"], "creation": [">=", _since()]},
		)
		if used >= most:
			breaches.append(
				("Maximum requests per person in 30 days", _("{0} requests in the last 30 days, maximum {1}").format(used, most))
			)
	_notice(rule, task, breaches)
	_under_review(rule, task, breaches)
	return judge(LEAVE, rule, breaches)


# ---------------------------------------------------------------- collaboration


def check_collaboration(task, user: str, share_offered: float) -> Outcome | None:
	rule = rule_for(COLLABORATION, task)
	if not rule:
		return None
	from anant.services.requests import HELP_PENDING
	from anant.services.team import is_member

	breaches = []
	most = _number(rule, "Maximum collaborators per task")
	if most:
		# open requests, and people who joined through one and are still on the task
		asked = frappe.get_all(
			"Anant Collaboration Request",
			filters={"task": task.name, "status": ["in", [*HELP_PENDING, "Accepted"]]},
			fields=["ask_user", "status"],
		)
		used = len({r.ask_user for r in asked if r.status != "Accepted" or is_member(task, r.ask_user)})
		if used >= most:
			breaches.append(("Maximum collaborators per task", _("{0} collaborators already assigned, maximum {1}").format(used, most)))
	most = value(rule, "Maximum share offered per request (%)")
	if most and flt(share_offered) > most:
		breaches.append(
			("Maximum share offered per request (%)", _("{0}% offered, maximum {1}%").format(flt(share_offered, 2), flt(most, 2)))
		)
	most = _number(rule, "Maximum requests per person in 30 days")
	if most:
		used = frappe.db.count(
			"Anant Collaboration Request", {"requested_by": user, "status": ["!=", "Withdrawn"], "creation": [">=", _since()]}
		)
		if used >= most:
			breaches.append(
				("Maximum requests per person in 30 days", _("{0} requests in the last 30 days, maximum {1}").format(used, most))
			)
	_under_review(rule, task, breaches)
	return judge(COLLABORATION, rule, breaches)


# ---------------------------------------------------------------- out of office


def _days_in_year(year: int, start, end) -> int:
	return max(date_diff(min(end, getdate(f"{year}-12-31")), max(start, getdate(f"{year}-01-01"))) + 1, 0)


def check_out_of_office(doc):
	rule = rule_for(OUT_OF_OFFICE, doc=doc)
	if not rule:
		return None
	breaches = []
	days = date_diff(getdate(doc.to_date), getdate(doc.from_date)) + 1
	most = _number(rule, "Maximum days per period")
	if most and days > most:
		breaches.append(("Maximum days per period", _("{0} days, maximum {1}").format(days, most)))
	need = _number(rule, "Minimum notice before start (days)")
	if need:
		notice = date_diff(getdate(doc.from_date), getdate(today()))
		if notice < need:
			breaches.append(
				("Minimum notice before start (days)", _("starts in {0} days, minimum notice {1}").format(max(notice, 0), need))
			)
	most = _number(rule, "Maximum days per calendar year")
	if most:
		first, last = getdate(doc.from_date), getdate(doc.to_date)
		taken = frappe.get_all(
			"Anant Delegation",
			filters={
				"from_user": doc.from_user,
				"name": ["!=", doc.name or ""],
				"status": ["!=", "Declined"],
				"from_date": ["<=", f"{last.year}-12-31"],
				"to_date": [">=", f"{first.year}-01-01"],
			},
			fields=["from_date", "to_date", "active", "modified"],
		)
		# a period over New Year counts in each year for the days that fall in it
		totals = []
		for year in range(first.year, last.year + 1):
			total = _days_in_year(year, first, last)
			for row in taken:
				end = getdate(row.to_date)
				if not row.active:  # ended early: the days after that were not taken
					end = min(end, getdate(row.modified))
				total += _days_in_year(year, getdate(row.from_date), end)
			totals.append(total)
		if max(totals) > most:
			breaches.append(
				("Maximum days per calendar year", _("{0} days this calendar year including this period, maximum {1}").format(max(totals), most))
			)
	if has(rule, "Reason required") and not (doc.get("reason") or "").strip():
		breaches.append(("Reason required", _("a reason is required")))
	if has(rule, "Stand-in must belong to the same company") and doc.get("company"):
		from anant.services.access import user_can_access_company

		if not user_can_access_company(doc.to_user, doc.company):
			breaches.append(("Stand-in must belong to the same company", _("the delegate does not belong to {0}").format(doc.company)))
	return judge(OUT_OF_OFFICE, rule, breaches)


# ---------------------------------------------------------------- reviews


def check_review_submission(task):
	rule = rule_for(REVIEW, task)
	if not rule:
		return None
	breaches = []
	most = _number(rule, "Maximum review rounds per task")
	done = cint(frappe.db.get_value("Task", task.name, "anant_review_round"))
	if most and done >= most:
		breaches.append(("Maximum review rounds per task", _("{0} review rounds already completed, maximum {1}").format(done, most)))
	need = value(rule, "Minimum hours between submissions")
	if need:
		last = frappe.get_all(
			"Anant Review Round",
			filters={"task": task.name, "decided_on": ["is", "set"]},
			fields=["decided_on"],
			order_by="decided_on desc",
			limit=1,
		)
		if last:
			hours = time_diff_in_hours(now_datetime(), last[0].decided_on)
			if hours < need:
				breaches.append(
					(
						"Minimum hours between submissions",
						_("{0} hours since the last decision, minimum {1}").format(flt(max(hours, 0), 1), flt(need, 1)),
					)
				)
	if has(rule, "Attachment required to submit") and not frappe.db.exists(
		"File", {"attached_to_doctype": "Task", "attached_to_name": task.name}
	):
		breaches.append(("Attachment required to submit", _("an attachment is required before submission")))
	return judge(REVIEW, rule, breaches)


# ---------------------------------------------------------------- inspections


def _inspection_rule(check, task):
	from anant.services.checks import kind_of

	return rule_for(INSPECTION, task, inspection_type=kind_of(check.doctype))


def check_inspection_result(check, task):
	"""On recording a failed inspection."""
	rule = _inspection_rule(check, task)
	if not rule:
		return None
	from anant.services.templates import ANSWER_FIELDS

	failed = [r for r in check.readings if r.status == "Rejected"]
	if not failed:
		return None
	breaches = []
	if has(rule, "Notes required on a failed inspection") and not (check.get("notes") or "").strip():
		breaches.append(("Notes required on a failed inspection", _("notes are required on a failed inspection")))
	if has(rule, "Photo required on failed points"):
		missing = [r.specification for r in failed if not r.get(ANSWER_FIELDS["photo"])]
		if missing:
			breaches.append(("Photo required on failed points", _("a photo is required for: {0}").format(", ".join(missing))))
	return judge(INSPECTION, rule, breaches)


def check_recheck(check, task):
	rule = _inspection_rule(check, task)
	most = _number(rule, "Maximum re-inspections") if rule else 0
	if not most:
		return None
	done, name, seen = 0, check.name, set()
	while name and name not in seen:  # the failed check and the checks it repeated
		seen.add(name)
		name = frappe.db.get_value(check.doctype, name, "recheck_of")
		if name:
			done += 1
	breaches = []
	if done >= most:
		breaches.append(("Maximum re-inspections", _("{0} re-inspections already conducted, maximum {1}").format(done, most)))
	return judge(INSPECTION, rule, breaches)


def check_postpone(check, task, until):
	rule = _inspection_rule(check, task)
	most = _number(rule, "Maximum postponement (days)") if rule else 0
	if not most:
		return None
	days = date_diff(getdate(until), getdate(today()))
	breaches = []
	if days > most:
		breaches.append(("Maximum postponement (days)", _("{0} days, maximum {1}").format(days, most)))
	return judge(INSPECTION, rule, breaches)


def check_waive(check, task):
	rule = _inspection_rule(check, task)
	if not rule or not has(rule, "Waiver not allowed"):
		return None
	return judge(INSPECTION, rule, [("Waiver not allowed", _("this inspection cannot be waived"))])
