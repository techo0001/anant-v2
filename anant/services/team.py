"""Task users: the owner and contributors on a task, with their share of the work.

People on the team get the Task shared with them (read and write) through document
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


def former_members(task) -> list[str]:
	"""People who were on the task and left (separation of duties still covers them)."""
	if isinstance(task, str):
		text = frappe.db.get_value("Task", task, "anant_former_members") if frappe.get_meta("Task").has_field("anant_former_members") else ""
	else:
		text = task.get("anant_former_members")
	return [line.strip() for line in (text or "").splitlines() if line.strip()]


def involved_users(task) -> list[str]:
	"""The task's users now, and the ones who left it."""
	now = team_users(task) if not isinstance(task, str) else frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task", "parent": task}, pluck="user"
	)
	return list(dict.fromkeys(now + former_members(task)))


def is_involved(task, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return is_member(task, user) or user in former_members(task)


def remember_leavers(task, before):
	"""People who left the team in this save are kept on the task (Former task users), so they
	cannot come back as its reviewer, inspector or approver."""
	if before is None or not frappe.get_meta("Task").has_field("anant_former_members"):
		return
	gone = [u for u in team_users(before) if u not in team_users(task)]
	if not gone:
		return
	known = former_members(task)
	task.anant_former_members = "\n".join(known + [u for u in gone if u not in known])


def is_member(task, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if isinstance(task, str):
		return bool(
			frappe.db.exists("Anant Task Member", {"parenttype": "Task", "parent": task, "user": user})
		)
	return user in team_users(task)


def fill_from_owner_field(task):
	"""A new task made from the quick-entry pop-up names its owner in the Task Owner field: that
	person becomes the Owner row of the Users tab, with the whole share. The field is only an input,
	so it is cleared either way."""
	owner = task.get("anant_task_owner")
	if owner and not task.get("anant_team"):
		task.append(
			"anant_team",
			{"user": owner, "member_role": OWNER, "share": 100, "joined_on": today(), "joined_via": "Assigned"},
		)
	if task.meta.has_field("anant_task_owner"):
		task.anant_task_owner = None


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
			frappe.throw(_("{0} is assigned to this task more than once.").format(row.full_name or row.user))
		seen.add(row.user)
		if row.member_role == OWNER:
			owners += 1
		if flt(row.share) < 0:
			frappe.throw(_("Work share cannot be negative."))
		total += flt(row.share)
		if not row.joined_on:
			row.joined_on = today()
	if owners != 1:
		frappe.throw(_("A task must have exactly one Task Owner."))
	if total and abs(total - 100) > 0.01:
		frappe.throw(_("Work shares total {0}%. The total must be 100%.").format(flt(total, 2)))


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


def notify_new_members(task, before=None):
	"""Tell people someone else put on the task users: a new Task Owner, a new Contributor, or a
	Contributor made the owner. Anant's own flows (hand over, collaboration) tell people themselves
	and are skipped, and nobody is told about a change they made."""
	if task.flags.get("anant_internal") or task.get("is_template"):
		return
	from anant.services import activity
	from anant.services.common import pct

	old = {r.user: r.member_role for r in ((before.get("anant_team") if before else None) or []) if r.user}
	me = frappe.session.user
	by = frappe.utils.get_fullname(me)
	for row in task.get("anant_team") or []:
		if not row.user or row.user == me:
			continue
		was = old.get(row.user)
		if row.member_role == OWNER and was != OWNER:
			subject = _("{0} assigned you as Task Owner: {1}").format(by, task.subject)
		elif was is None:
			subject = _("{0} assigned you to {1} as Contributor ({2}% work share)").format(by, task.subject, pct(row.share))
		else:
			continue
		activity.notify(row.user, subject, doc=task)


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


def share_read(task_name: str, user: str, reason: str | None = None, reference=None):
	"""Read access for a reviewer, inspector or invitee who is not on the team. With a reason, the
	share is recorded (Anant Task Share) so it can be taken back when the reason closes (audit
	F-07). A share the person already had for another cause (their own, or given by hand) is never
	recorded, so it is never taken away."""
	if not user:
		return
	existing = frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task_name, "user": user})
	if existing and not frappe.db.exists("Anant Task Share", {"task": task_name, "user": user}):
		return  # not Anant's to take back later
	if not existing:
		frappe.share.add_docshare(
			"Task", task_name, user, read=1, write=0, flags={"ignore_share_permission": True}, notify=0
		)
	if not reason:
		return
	ref_doctype = reference.doctype if reference is not None else None
	ref_name = reference.name if reference is not None else None
	if not frappe.db.exists(
		"Anant Task Share",
		{"task": task_name, "user": user, "reason": reason, "reference_doctype": ref_doctype, "reference_name": ref_name},
	):
		frappe.get_doc(
			{
				"doctype": "Anant Task Share",
				"task": task_name,
				"user": user,
				"reason": reason,
				"reference_doctype": ref_doctype,
				"reference_name": ref_name,
			}
		).insert(ignore_permissions=True)


def release(task_name: str, reason: str, reference=None, user: str | None = None):
	"""A reason for sharing closed (a review round ended, an inspection finished, an invitation was
	declined): drop its records, and take the share back from anyone left with no other reason,
	who is not on the team and has no open inspection on the task."""
	filters = {"task": task_name, "reason": reason}
	if reference is not None:
		filters.update(reference_doctype=reference.doctype, reference_name=reference.name)
	if user:
		filters["user"] = user
	rows = frappe.get_all("Anant Task Share", filters=filters, fields=["name", "user"])
	for row in rows:
		frappe.db.delete("Anant Task Share", {"name": row.name})
	for person in {r.user for r in rows}:
		if frappe.db.exists("Anant Task Share", {"task": task_name, "user": person}):
			continue
		if is_member(task_name, person) or _has_open_work(task_name, person):
			continue
		if frappe.db.get_value("DocShare", {"share_doctype": "Task", "share_name": task_name, "user": person}, "write"):
			continue  # someone gave them write access by hand since
		unshare(task_name, person)


def unshare(task_name: str, user: str):
	name = frappe.db.get_value("DocShare", {"share_doctype": "Task", "share_name": task_name, "user": user})
	if name:
		frappe.delete_doc(
			"DocShare", name, ignore_permissions=True, flags=frappe._dict(ignore_share_permission=True)
		)


def _has_open_work(task_name: str, user: str) -> bool:
	for doctype, field in (("Anant Quality Inspection", "inspector"), ("Anant Safety Inspection", "inspector")):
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
	"""Add a person to the team. take_share_from moves that much share from another member, who is
	remembered on the new row (share_from) so the share goes back to them if the person leaves."""
	if is_member(task, user):
		frappe.throw(_("{0} is already assigned to this task.").format(user))
	gave = None
	if take_share_from and share:
		giver = _row(task, take_share_from)
		if not giver or flt(giver.share) < flt(share):
			frappe.throw(_("{0} does not hold a {1}% work share to transfer.").format(take_share_from, share))
		giver.share = flt(giver.share) - flt(share)
		gave = take_share_from
	task.append(
		"anant_team",
		{
			"user": user,
			"member_role": member_role,
			"share": share,
			"joined_on": today(),
			"joined_via": via,
			"share_from": gave,
		},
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


def share_receiver(task, user: str) -> str | None:
	"""Who gets a leaving member's share: the person who gave it to them, while that person is still
	on the task, otherwise the Task Owner."""
	row = _row(task, user)
	giver = row.get("share_from") if row else None
	if giver and giver != user and _row(task, giver):
		return giver
	return task_owner(task)


def remove_member(task, user: str, give_share_to: str | None = None) -> str | None:
	"""Take a Contributor off the team. Their share goes to give_share_to, or back to whoever gave
	it to them (see share_receiver). Returns the user who got the share."""
	row = _row(task, user)
	if not row:
		return None
	if row.member_role == OWNER:
		frappe.throw(_("The Task Owner cannot exit the task until a new Task Owner is assigned."))
	close_assignments(task.name, user)
	receiver = _row(task, give_share_to or share_receiver(task, user))
	if receiver:
		receiver.share = flt(receiver.share) + flt(row.share)
	task.remove(row)
	_pass_on_share_from(task, user, receiver.user if receiver else task_owner(task))
	return receiver.user if receiver else None


def backfill_share_from() -> int:
	"""Fill share_from on collaborators who joined before it was kept, from the collaboration
	requests they accepted. Only empty rows, and givers still on the task, are filled. Returns how
	many rows were filled (run by a patch and after the v1 import)."""
	accepted = frappe.get_all(
		"Anant Collaboration Request",
		filters={"status": "Accepted", "share_offered": [">", 0], "share_giver": ["is", "set"]},
		fields=["task", "ask_user", "share_giver"],
		order_by="creation desc",  # the latest request for a person wins
	)
	filled, seen = 0, set()
	for req in accepted:
		key = (req.task, req.ask_user)
		if key in seen or req.share_giver == req.ask_user:
			continue
		seen.add(key)
		members = {
			m.user: m
			for m in frappe.get_all(
				"Anant Task Member",
				filters={"parenttype": "Task", "parent": req.task},
				fields=["name", "user", "share_from"],
			)
		}
		row = members.get(req.ask_user)
		if row is None or row.share_from or req.share_giver not in members:
			continue
		frappe.db.set_value("Anant Task Member", row.name, "share_from", req.share_giver, update_modified=False)
		filled += 1
	return filled


def _pass_on_share_from(task, gone: str, to: str | None):
	"""Shares that `gone` gave out now count as given by `to`, who took over their share."""
	for r in task.get("anant_team") or []:
		if r.get("share_from") == gone:
			r.share_from = to if to != r.user else None


def transfer_owner(task, from_user: str, to_user: str, via: str = "Hand over"):
	"""Make to_user the owner with from_user's share. from_user leaves the team."""
	old = _row(task, from_user)
	if not old or old.member_role != OWNER:
		frappe.throw(_("{0} is not the Task Owner of this task.").format(from_user))
	new = _row(task, to_user)
	if not new:
		task.append(
			"anant_team",
			{"user": to_user, "member_role": HELPER, "share": 0, "joined_on": today(), "joined_via": via},
		)
		new = _row(task, to_user)
	new.share = flt(new.share) + flt(old.share)
	new.member_role = OWNER
	new.share_from = None  # the owner's share is theirs, not given by anyone
	task.remove(old)
	_pass_on_share_from(task, from_user, to_user)
	close_assignments(task.name, from_user)


def _row(task, user):
	for row in task.get("anant_team") or []:
		if row.user == user:
			return row
	return None


def on_todo_change(todo, method=None):
	"""ToDo hook: someone assigned to a Task joins its task team.

	Assigned To is written after the task is saved, so a task made first and assigned later
	(the usual way) would otherwise have no team, and its people would not get the Task menu.
	The first person becomes the owner. Removing an assignment does not remove anyone: leaving a
	task goes through Leave this task.
	"""
	if todo.reference_type != "Task" or todo.status != "Open" or not todo.allocated_to:
		return
	if frappe.flags.in_migrate or frappe.flags.in_install or frappe.flags.get("anant_internal_import"):
		return
	from anant.constants import CAN_ASSIGN
	from anant.services.access import has_access, user_can_access_project

	task = todo.reference_name
	if not frappe.db.exists("Task", task):
		return
	project, company = frappe.db.get_value("Task", task, ["project", "company"])
	if frappe.session.user != "Administrator" and not has_access(CAN_ASSIGN, company=company):
		return  # assigning someone does not make them a task user without the permission
	if not user_can_access_project(todo.allocated_to, project, company):
		return  # someone who cannot see the project does not join its tasks
	# lock the task first and read its team after the lock: two assignments at once must not both
	# see an empty team and both add an owner (audit F-12)
	frappe.db.get_value("Task", task, "name", for_update=True)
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
		_("{0} assigned to the task as {1}").format(
			row.full_name or row.user, _("owner") if row.member_role == OWNER else _("contributor")
		),
	)
