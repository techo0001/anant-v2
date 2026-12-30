"""Service levels on the standard Service Level Agreement.

Each of Anant's waiting records (review rounds, requests for more time, hand overs, collaboration
requests and inspections) has a Service Level Agreement for its doctype: how long it may wait,
on which days and hours, which statuses pause the clock and which statuses end it. The standard
hourly job marks a record whose time runs out as Failed, and a standard Notification on that
change tells the managers. Administrators change the hours, working days, holidays and who is
told in Service Level Agreement and Notification, like any other.

install makes the agreements and notifications once (a patch uses the hours a site had in Anant
Company Settings); nothing here runs on a schedule of its own. The morning summary is two
standard Notifications to each task's users: the day a task is due and the day after it is late.
"""

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime, time_diff_in_hours

from anant.constants import CHECK_DOCTYPES

DEFAULT_HOURS = {"review": 24, "approval": 24, "check": 48}
PRIORITY = "Medium"
HOLIDAY_LIST = "Anant every day"

# For each doctype: the kind of wait, the statuses that pause the clock and those that end it.
WAITS = {
	"Anant Review Round": ("review", (), ("Approved", "Sent back", "Withdrawn")),
	"Anant Deadline Extension": ("approval", (), ("Approved", "Rejected", "Withdrawn")),
	"Anant Handover": ("approval", ("Waiting for new owner",), ("Done", "Declined", "Rejected", "Withdrawn")),
	"Anant Collaboration Request": ("approval", ("Waiting for answer",), ("Accepted", "Declined", "Withdrawn")),
	**{
		doctype: ("check", ("Planned", "Postponed"), ("Passed", "Failed", "Re-inspected", "Cancelled", "Waived"))
		for doctype in CHECK_DOCTYPES.values()
	},
}
TITLES = {
	"Anant Review Round": "Anant reviews",
	"Anant Deadline Extension": "Anant requests for more time",
	"Anant Handover": "Anant hand overs",
	"Anant Collaboration Request": "Anant collaboration requests",
	"Anant Quality Inspection": "Anant quality inspections",
	"Anant Safety Inspection": "Anant safety inspections",
}
# the kind of row on the Approvals screen -> its doctype
APPROVAL_DOCTYPES = {
	"extension": "Anant Deadline Extension",
	"handover": "Anant Handover",
	"leave": "Anant Handover",
	"help": "Anant Collaboration Request",
	"help_info": "Anant Collaboration Request",
}


def sla_name(doctype: str, company: str | None = None) -> str:
	"""The Service Level name (the agreement's own title) Anant uses for doctype and company."""
	return f"{TITLES[doctype]} - {company}" if company else TITLES[doctype]


def agreement(doctype: str, company: str | None = None) -> str | None:
	"""The Service Level Agreement Anant made for doctype (and company), if it is there."""
	return frappe.db.get_value(
		"Service Level Agreement", {"service_level": sla_name(doctype, company), "document_type": doctype}
	)


def sla_hours(doctype: str, company: str | None = None) -> float:
	"""The hours a record of `doctype` may wait, from its Service Level Agreement."""
	for name in filter(None, [agreement(doctype, company) if company else None, agreement(doctype)]):
		seconds = frappe.db.get_value(
			"Service Level Priority", {"parenttype": "Service Level Agreement", "parent": name}, "resolution_time"
		)
		if seconds:
			return round(float(seconds) / 3600, 1)
	return DEFAULT_HOURS[WAITS[doctype][0]]


def annotate(rows, doctype: str | None, since_field: str):
	"""Add age_hours, sla_hours and sla_breached to each row. The breach is the Service Level
	Agreement's own: Failed, or still waiting after its "Resolution By"."""
	now = now_datetime()
	by_doctype: dict[str, list] = {}
	for r in rows:
		dt = doctype or APPROVAL_DOCTYPES.get(r.get("kind")) or r.get("doctype")
		if dt in WAITS:
			by_doctype.setdefault(dt, []).append(r)
	for dt, items in by_doctype.items():
		meta = frappe.get_meta(dt)
		state = {}
		if meta.has_field("agreement_status"):
			state = {
				s.name: s
				for s in frappe.get_all(
					dt,
					filters={"name": ["in", [r.get("name") for r in items]]},
					fields=["name", "agreement_status", "sla_resolution_by"],
				)
			}
		for r in items:
			since = r.get(since_field) or r.get("creation")
			if not since:
				continue
			r["age_hours"] = int(max(time_diff_in_hours(now, get_datetime(since)), 0))
			r["sla_hours"] = sla_hours(dt, r.get("company"))
			s = state.get(r.get("name"))
			due = s and s.sla_resolution_by
			r["sla_due_by"] = due
			r["sla_breached"] = 1 if s and (s.agreement_status == "Failed" or (due and get_datetime(due) < now)) else 0
	return rows


def service_level_doc(doctype: str, hours: float, company: str | None = None):
	"""A Service Level Agreement for one of Anant's waiting doctypes (not saved)."""
	kind, hold, done = WAITS[doctype]
	seconds = int(float(hours) * 3600)
	return frappe.get_doc(
		{
			"doctype": "Service Level Agreement",
			"service_level": sla_name(doctype, company),
			"document_type": doctype,
			"description": _("Service level for Anant {0}.").format(_(TITLES[doctype].replace("Anant ", ""))),
			"enabled": 1,
			"default_service_level_agreement": 0 if company else 1,
			"condition": f"doc.company == {company!r}" if company else None,
			"default_priority": PRIORITY,
			"holiday_list": HOLIDAY_LIST,
			"apply_sla_for_resolution": 1,
			"priorities": [
				{"priority": PRIORITY, "response_time": seconds, "resolution_time": seconds, "default_priority": 1}
			],
			"support_and_resolution": [
				{"workday": day, "start_time": "00:00:00", "end_time": "23:59:59"}
				for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
			],
			"pause_sla_on": [{"status": s} for s in hold],
			"sla_fulfilled_on": [{"status": s} for s in done],
		}
	)


def ensure_basics():
	"""What every Anant service level needs: the priority and an every-day holiday list."""
	if not frappe.db.exists("Issue Priority", PRIORITY):
		frappe.get_doc({"doctype": "Issue Priority", "name": PRIORITY}).insert(ignore_permissions=True)
	if not frappe.db.exists("Holiday List", HOLIDAY_LIST):
		frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": HOLIDAY_LIST,
				"from_date": "2020-01-01",
				"to_date": "2099-12-31",
			}
		).insert(ignore_permissions=True)
	frappe.db.set_single_value("Support Settings", "track_service_level_agreement", 1)


def setup_service_levels(company_hours: dict | None = None):
	"""Make Anant's Service Level Agreements that are missing: one for each waiting doctype, and one
	per company whose hours differ (company_hours: {company: {"review": h, "approval": h, "check": h}})."""
	ensure_basics()
	for doctype, (kind, _hold, _done) in WAITS.items():
		if not frappe.db.exists("Service Level Agreement", {"document_type": doctype, "default_service_level_agreement": 1}):
			service_level_doc(doctype, DEFAULT_HOURS[kind]).insert(ignore_permissions=True)
		for company, hours in (company_hours or {}).items():
			wanted = hours.get(kind) or DEFAULT_HOURS[kind]
			if wanted == DEFAULT_HOURS[kind] or agreement(doctype, company):
				continue
			service_level_doc(doctype, wanted, company).insert(ignore_permissions=True)
	setup_breach_notifications()


# ---------------------------------------------------------------- telling the managers

NOTIFY_ROLES = {
	"review": ("Anant Project Manager", "Projects Manager"),
	"approval": ("Anant Project Manager", "Projects Manager"),
	"check": ("Anant Quality Manager", "Anant Safety Manager", "Quality Manager", "Anant Project Manager"),
}


def notification_name(doctype: str) -> str:
	return f"{TITLES[doctype]} over their service level"


def setup_breach_notifications():
	"""A standard Notification per waiting doctype: when its Service Level Agreement fails, the
	managers get a system notification. Made once; change the people in the Notification."""
	for doctype, (kind, _hold, _done) in WAITS.items():
		name = notification_name(doctype)
		if frappe.db.exists("Notification", name):
			continue
		subject = _("{0} on {1} has breached its service level").format(
			"{{ doc.doctype.replace('Anant ', '') }}", "{{ doc.task_subject or doc.task }}"
		)
		frappe.get_doc(
			{
				"doctype": "Notification",
				"name": name,
				"subject": subject,
				"document_type": doctype,
				"event": "Value Change",
				"value_changed": "agreement_status",
				"condition": "doc.agreement_status == 'Failed'",
				"channel": "System Notification",
				"enabled": 1,
				"message": subject,
				"recipients": [
					{"receiver_by_role": role} for role in NOTIFY_ROLES[kind] if frappe.db.exists("Role", role)
				],
			}
		).insert(ignore_permissions=True)


# ---------------------------------------------------------------- reminders to the task's people

REMINDERS = {
	"Anant task due today": ("Days Before", 0, _("{0} is due today")),
	"Anant task late": ("Days After", 1, _("{0} is overdue")),
}


def reminder_status() -> list[dict]:
	"""The two task reminders as they are set in Notification, for Anant Settings."""
	rows = {
		n.name: n.enabled
		for n in frappe.get_all("Notification", filters={"name": ["in", list(REMINDERS)]}, fields=["name", "enabled"])
	}
	return [{"name": name, "enabled": rows.get(name, 0), "exists": name in rows} for name in REMINDERS]


def switch_reminder(name: str, enabled: bool):
	"""Switch one of the task reminders on or off: the switch is the Notification's own Enabled. One
	that was deleted is made again when it is switched on."""
	if name not in REMINDERS:
		frappe.throw(_("Unknown reminder {0}.").format(name))
	if not frappe.db.exists("Notification", name):
		if not enabled:
			return
		_make_reminder(name, enabled=True)
		return
	doc = frappe.get_doc("Notification", name)
	doc.enabled = 1 if enabled else 0
	doc.save(ignore_permissions=True)


def setup_task_reminders(companies=None, enabled: bool = False):
	"""Two standard Notifications to each task's users: on the day a task is due, and the day after
	when it is not finished. Made once, switched off unless asked (companies: only tasks of these
	companies). Change or switch them on in Notification."""
	for name in REMINDERS:
		if not frappe.db.exists("Notification", name):
			_make_reminder(name, companies, enabled)


def _make_reminder(name: str, companies=None, enabled: bool = False):
	event, days, words = REMINDERS[name]
	condition = "doc.status not in ('Completed', 'Cancelled', 'Template')"
	if companies:
		condition += f" and doc.company in {tuple(sorted(companies))!r}"
	subject = words.format("{{ doc.subject }}")
	frappe.get_doc(
		{
			"doctype": "Notification",
			"name": name,
			"subject": subject,
			"document_type": "Task",
			"event": event,
			"days_in_advance": days,
			"date_changed": "exp_end_date",
			"condition_type": "Python",
			"condition": condition,
			"channel": "System Notification",
			"enabled": 1 if enabled else 0,
			"message": subject,
			"recipients": [{"receiver_by_document_field": "user,anant_team"}],
		}
	).insert(ignore_permissions=True)
