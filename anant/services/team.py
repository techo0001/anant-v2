"""Task users: the owner and contributors on a task, with their share of the work.

People on the team get the Task shared with them (read and write) through ERPNext document
sharing, so they can open it without any broad Task permission. Leaving the team removes the share.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, today

OWNER = "Owner"
HELPER = "Contributor"


def team_users(task) -> list[str]:
	return [row.user for row in (task.get("anant_team") or []) if row.user]


def task_owner(task) -> str | None:
	for row in task.get("anant_team") or []:
		if row.member_role == OWNER:
			return row.user
	return None


def is_member(task, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if isinstance(task, str):
		return bool(
			frappe.db.exists("Anant Task Member", {"parenttype": "Task", "parent": task, "user": user})
		)
	return user in team_users(task)


def fill_from_assignments(task):
	"""A new task with no team gets one from its Assigned To list: first person owns it."""
	if task.get("anant_team"):
		return
	assigned = json.loads(task.get("_assign") or "[]")
	for idx, user in enumerate(assigned):
		task.append(
			"anant_team",
			{
				"user": user,
				"member_role": OWNER if idx == 0 else HELPER,
				"share": 100 if idx == 0 else 0,
				"joined_on": today(),
				"joined_via": "Assigned",
			},
		)


def validate(task):
	rows = task.get("anant_team") or []
	if not rows:
		return
	seen = set()
	owners = 0
	total = 0.0
	for row in rows:
		if row.user in seen:
			frappe.throw(_("{0} is in the task users twice.").format(row.full_name or row.user))
		seen.add(row.user)
		if row.member_role == OWNER:
			owners += 1
		if flt(row.share) < 0:
			frappe.throw(_("A share of work cannot be below zero."))
		total += flt(row.share)
		if not row.joined_on:
			row.joined_on = today()
	if owners != 1:
		frappe.throw(_("A task needs exactly one owner in its users."))
	if total and abs(total - 100) > 0.01:
		frappe.throw(_("Shares of work add up to {0}%. They need to add up to 100%.").format(flt(total, 2)))


def sync_shares(task):
	"""Share the task with everyone on the team, and un-share people who left."""
	before = task.get_doc_before_save()
	old = set(team_users(before)) if before else set()
	new = set(team_users(task))
	flags = {"ignore_share_permission": True}
	for user in new - old:
		frappe.share.add_docshare("Task", task.name, user, read=1, write=1, flags=flags, notify=0)
	for user in old - new:
		# keep shares for people who still have another reason to see the task
		if not _has_open_work(task.name, user):
			unshare(task.name, user)


def share_write(task_name: str, user: str):
	"""Read and write access for a team member (adds to, or upgrades, any existing share)."""
	if not user:
		return
	if frappe.db.exists(
		"DocShare", {"share_doctype": "Task", "share_name": task_name, "user": user, "read": 1, "write": 1}
	):
		return
	frappe.share.add_docshare(
		"Task", task_name, user, read=1, write=1, flags={"ignore_share_permission": True}, notify=0
	)


def share_read(task_name: str, user: str):
	"""Read access for a reviewer or inspector who is not on the team."""
	if user and not frappe.db.exists(
		"DocShare", {"share_doctype": "Task", "share_name": task_name, "user": user}
	):
		frappe.share.add_docshare(
			"Task", task_name, user, read=1, write=0, flags={"ignore_share_permission": True}, notify=0
		)


def unshare(task_name: str, user: str):
	name = frappe.db.get_value("DocShare", {"share_doctype": "Task", "share_name": task_name, "user": user})
	if name:
		frappe.delete_doc(
			"DocShare", name, ignore_permissions=True, flags=frappe._dict(ignore_share_permission=True)
		)


def _has_open_work(task_name: str, user: str) -> bool:
	for doctype, field in (("Anant Quality Check", "inspector"), ("Anant Safety Check", "inspector")):
		if frappe.db.exists(doctype, {"task": task_name, field: user, "status": ["in", ["Planned", "Open"]]}):
			return True
	return False


def add_member(
	task,
	user: str,
	member_role: str = HELPER,
	share: float = 0,
	via: str = "Assigned",
	take_share_from: str | None = None,
):
	"""Add a person to the team. take_share_from moves that much share from another member."""
	if is_member(task, user):
		frappe.throw(_("{0} is already one of the task users.").format(user))
	if take_share_from and share:
		giver = _row(task, take_share_from)
		if not giver or flt(giver.share) < flt(share):
			frappe.throw(_("{0} does not have {1}% to give.").format(take_share_from, share))
		giver.share = flt(giver.share) - flt(share)
	task.append(
		"anant_team",
		{"user": user, "member_role": member_role, "share": share, "joined_on": today(), "joined_via": via},
	)


def close_assignments(task_name: str, user: str):
	"""Someone who leaves a task keeps no open Assigned To on it (editing that ToDo later would
	bring them back onto the team)."""
	for todo in frappe.get_all(
		"ToDo",
		filters={"reference_type": "Task", "reference_name": task_name, "allocated_to": user, "status": "Open"},
		pluck="name",
	):
		frappe.db.set_value("ToDo", todo, "status", "Cancelled")
	if task_name and frappe.db.exists("Task", task_name):
		assigned = [u for u in json.loads(frappe.db.get_value("Task", task_name, "_assign") or "[]") if u != user]
		frappe.db.set_value("Task", task_name, "_assign", json.dumps(assigned), update_modified=False)


def remove_member(task, user: str, give_share_to: str | None = None):
	row = _row(task, user)
	if not row:
		return
	close_assignments(task.name, user)
	if row.member_role == OWNER:
		frappe.throw(_("The owner cannot leave the task until someone else owns it."))
	receiver = _row(task, give_share_to) if give_share_to else _row(task, task_owner(task))
	if receiver:
		receiver.share = flt(receiver.share) + flt(row.share)
	task.remove(row)


def transfer_owner(task, from_user: str, to_user: str, via: str = "Hand over"):
	"""Make to_user the owner with from_user's share. from_user leaves the team."""
	old = _row(task, from_user)
	if not old or old.member_role != OWNER:
		frappe.throw(_("{0} does not own this task.").format(from_user))
	new = _row(task, to_user)
	if not new:
		task.append(
			"anant_team",
			{"user": to_user, "member_role": HELPER, "share": 0, "joined_on": today(), "joined_via": via},
		)
		new = _row(task, to_user)
	new.share = flt(new.share) + flt(old.share)
	new.member_role = OWNER
	task.remove(old)
	close_assignments(task.name, from_user)


def _row(task, user):
	for row in task.get("anant_team") or []:
		if row.user == user:
			return row
	return None


def on_todo_change(todo, method=None):
	"""ToDo hook: someone assigned to a Task joins its task team.

	ERPNext writes Assigned To after the task is saved, so a task made first and assigned later
	(the usual way) would otherwise have no team, and its people would not get the Task menu.
	The first person becomes the owner. Removing an assignment does not remove anyone: leaving a
	task goes through Leave this task.
	"""
	if todo.reference_type != "Task" or todo.status != "Open" or not todo.allocated_to:
		return
	if frappe.flags.in_import or frappe.flags.in_migrate or frappe.flags.in_install:
		return
	from anant.constants import DUTY_ASSIGN
	from anant.services.duties import has_duty

	if frappe.session.user != "Administrator" and not has_duty(DUTY_ASSIGN):
		return  # assigning someone does not make them a task user without the duty
	task = todo.reference_name
	if not frappe.db.exists("Task", task):
		return
	from anant.services.duties import user_can_access_project

	project, company = frappe.db.get_value("Task", task, ["project", "company"])
	if not user_can_access_project(todo.allocated_to, project, company):
		return  # someone who cannot see the project does not join its tasks
	members = frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task", "parent": task}, pluck="user"
	)
	if todo.allocated_to in members:
		return
	row = frappe.get_doc(
		{
			"doctype": "Anant Task Member",
			"parent": task,
			"parenttype": "Task",
			"parentfield": "anant_team",
			"idx": len(members) + 1,
			"user": todo.allocated_to,
			"full_name": frappe.utils.get_fullname(todo.allocated_to),
			"member_role": OWNER if not members else HELPER,
			"share": 100 if not members else 0,
			"joined_on": today(),
			"joined_via": "Assigned",
		}
	)
	row.db_insert()
	share_write(task, todo.allocated_to)
	from anant.services import activity

	activity.log(
		task,
		"Team change",
		_("{0} joined the task users as {1}").format(
			row.full_name or row.user, _("owner") if row.member_role == OWNER else _("contributor")
		),
	)
