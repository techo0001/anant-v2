"""The Anant Activity log and notifications.

Every stage change, review, check, hand over, extension and help request is written here.
The future points module reads this log, so the core modules never need to know about it.
"""

import frappe
from frappe.utils import now_datetime


def log(
	task,
	activity_type: str,
	summary: str,
	*,
	reference=None,
	from_stage=None,
	to_stage=None,
	workflow_state=None,
	user=None,
	from_workflow_state=None,
):
	"""task may be a Task document or a name."""
	if isinstance(task, str):
		task = frappe.db.get_value("Task", task, ["name", "project", "company"], as_dict=True)
	boss = frappe.flags.get("anant_acting_for")
	if boss and not user:
		# a delegate acted: the log names who did it and for whom
		summary = f"{summary} ({frappe._('acting for {0}').format(frappe.utils.get_fullname(boss))})"
	doc = frappe.get_doc(
		{
			"doctype": "Anant Activity",
			"task": task.name if task else None,
			"project": task.project if task else None,
			"company": task.company if task else None,
			"activity_type": activity_type,
			"user": user or frappe.session.user,
			"on": now_datetime(),
			"from_stage": from_stage,
			"to_stage": to_stage,
			"from_workflow_state": from_workflow_state,
			"workflow_state": workflow_state,
			"reference_doctype": reference.doctype if reference else None,
			"reference_name": reference.name if reference else None,
			"summary": summary,
		}
	)
	# a log line must never block the task save: the task itself may carry links that no longer
	# resolve (for example a Company in another app's fixtures that this site does not have)
	doc.flags.ignore_links = True
	doc.insert(ignore_permissions=True)
	wanted = task.company if task else None
	if doc.company != wanted:  # Frappe fills an empty Company link from the user's default
		doc.db_set("company", wanted, update_modified=False)
	return doc


def notify(
	users, subject: str, doc=None, doctype=None, name=None, message: str | None = None, from_user: str | None = None
):
	"""Send an ERPNext notification (bell icon) to each user except the sender. from_user shows
	someone else as the sender (blind audit sends check results to the team as Administrator)."""
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

	if isinstance(users, str):
		users = [users]
	users = sorted({u for u in (users or []) if u and u not in ("Guest", frappe.session.user)})
	if not users:
		return
	doctype = doc.doctype if doc else doctype
	name = doc.name if doc else name
	enqueue_create_notification(
		users,
		{
			"type": "Alert",
			"document_type": doctype,
			"document_name": name,
			"subject": subject,
			"email_content": message or subject,
			"from_user": from_user or frappe.session.user,
		},
	)
