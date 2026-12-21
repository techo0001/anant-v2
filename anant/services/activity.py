"""The Anant Activity log and notifications.

Every stage change, review, check, hand over, extension and help request is written here.
The future points module reads this log, so the core modules never need to know about it.
"""

import frappe
from frappe.utils import now_datetime

# Anant's own Notification Type (Frappe 16): its notifications show in the bell and, when Email
# notifications is on in Anant Settings, also go by email to everyone who has it ticked under
# Email notifications in their own Notification Settings. "Alert" is the bell only.
NOTIFICATION_TYPE = "Anant"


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


def forget_notified(*args, **kwargs):
	"""Start a new action: anyone may be notified again (hooks: before each request and job, and
	after each commit or rollback)."""
	frappe.local.anant_notified = None


def _not_told_yet(users: list[str], doctype: str | None, name: str | None) -> list[str]:
	"""The users not yet notified about this record in the current transaction (see notify)."""
	if not doctype or not name:
		return users
	told = getattr(frappe.local, "anant_notified", None)
	if told is None:
		told = frappe.local.anant_notified = set()
		frappe.db.after_commit.add(forget_notified)
		frappe.db.after_rollback.add(forget_notified)
	out = [u for u in users if (u, doctype, name) not in told]
	told.update((u, doctype, name) for u in out)
	return out


def notify(
	users,
	subject: str,
	doc=None,
	doctype=None,
	name=None,
	message: str | None = None,
	from_user: str | None = None,
	link: str | None = None,
):
	"""Send a notification (bell icon) to each user except the sender. from_user shows
	someone else as the sender (blind audit sends check results to the team as Administrator).

	One action tells each person about one record once: a single save can reach several of
	Anant's modules (a task entering review tells reviewers it is ready, and project managers that
	it moved), and someone who is both would otherwise get two notifications. The first, most
	specific one is kept. The memory lasts until the transaction is committed or rolled back.

	link: where clicking the notification goes, when that is not the record itself (for example
	My Work with the answer dialog open)."""
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

	if isinstance(users, str):
		users = [users]
	users = sorted({u for u in (users or []) if u and u not in ("Guest", frappe.session.user)})
	doctype = doc.doctype if doc else doctype
	name = doc.name if doc else name
	users = _not_told_yet(users, doctype, name)
	if "Administrator" in users:
		# Frappe finds the people to notify by email address, and the Administrator login is not
		# named after its email
		email = frappe.db.get_value("User", "Administrator", "email")
		users = [u for u in users if u != "Administrator"] + ([email] if email else [])
	if not users:
		return
	enqueue_create_notification(
		users,
		{
			"type": notification_type(),
			"document_type": doctype,
			"document_name": name,
			"subject": subject,
			"email_content": message or subject,
			"from_user": from_user or frappe.session.user,
			**({"link": link} if link else {}),
		},
	)


def notification_type() -> str:
	"""Anant's Notification Type when email notifications are on (and this Frappe has Notification
	Types), else "Alert", which Frappe shows in the bell and never emails."""
	from anant.services.settings import feature_on

	if (
		feature_on("email_notifications")
		and frappe.db.exists("DocType", "Notification Type")
		and frappe.db.exists("Notification Type", NOTIFICATION_TYPE)
	):
		return NOTIFICATION_TYPE
	return "Alert"
