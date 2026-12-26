"""Requests from the task users: more time, hand over, leave a task, collaboration.

Each request is its own record, so role permissions, the activity log and notifications work
on them like any other document. Approvals are listed together on the Approvals screen. Who
approves a request for more time, and in how many steps, is a standard Workflow (see
extension_flow).
"""

from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, get_datetime, getdate, now_datetime

from anant.constants import CAN_DECIDE, CAN_HANDOVER, CAN_SETUP, CAN_WORK, CLOSED_STAGES
from anant.services import activity, extension_flow, extension_rules
from anant.services.access import (
	acting_for,
	check_delegation,
	clears_acting_for,
	delegations_to,
	has_access,
	own_roles,
	require_access,
	require_any_access,
	user_can_access_project,
)
from anant.services.common import approvers_for, deciders_for, full_name, get_task, not_on_own_task, pct
from anant.services.settings import company_settings, get_settings, require_feature
from anant.services.team import (
	add_member,
	is_member,
	remove_member,
	share_read,
	task_owner,
	team_users,
	transfer_owner,
)

# ================================================================ deadline extensions


def answer_link(doc) -> str:
	"""Where a notification asking someone to answer a request takes them: My Work, with the
	answer dialog for that request open (its record is read-only in Desk)."""
	return f"/desk/anant-my-work?answer={quote(doc.doctype)}&name={quote(doc.name)}"


def approval_link(doc) -> str:
	"""Where a notification asking a manager to decide takes them: Approvals, with that request
	open."""
	return f"/desk/anant-approvals?open={quote(doc.name)}"


def request_extension(task_name: str, new_end_date: str, reason: str, evidence: str | None = None):
	require_feature("enable_extensions", "Deadline extensions")
	require_any_access(CAN_WORK)
	frappe.db.get_value("Task", task_name, "name", for_update=True)  # one request at a time
	task = get_task(task_name)
	if not is_member(task):
		frappe.throw(_("Only the task users can ask for a Deadline Extension."), frappe.PermissionError)
	if frappe.db.exists("Anant Deadline Extension", {"task": task.name, "status": "Waiting for approval"}):
		frappe.throw(_("A Deadline Extension request is already waiting on this task."))
	current = getdate(task.exp_end_date) if task.exp_end_date else None
	new = getdate(new_end_date)
	if current and new <= current:
		frappe.throw(_("The new due date must be after the current one."))
	extra = date_diff(new, current) if current else 0
	# the administrators' rule for this task: who may ask, evidence, and limits that refuse the
	# request or send it to a higher approver
	rule, breaches = extension_rules.check_request(task, frappe.session.user, extra, evidence)
	ext = frappe.new_doc("Anant Deadline Extension")
	ext.update(
		{
			"task": task.name,
			"requested_by": frappe.session.user,
			"current_end_date": current,
			"new_end_date": new,
			"extra_days": extra,
			"asked_days": extra,
			"reason": reason,
			"evidence": evidence,
			"status": "Waiting for approval",
			"extension_rule": rule.name if rule else None,
			"max_days": extension_rules.max_days(rule) if rule else 0,
			"needs_higher_approval": 1 if breaches else 0,
			"higher_approver_role": rule.higher_approver_role if breaches else None,
			"rule_breaches": "\n".join(breaches) or None,
		}
	)
	ext.insert(ignore_permissions=True)
	activity.log(
		task,
		"Deadline extension",
		_("Asked for {0} more days").format(ext.extra_days) if ext.extra_days else _("Asked for more time"),
		reference=ext,
	)
	activity.notify(
		step_approvers(ext, task) + ["Administrator"],
		_("{0} asks for more time on {1}").format(full_name(frappe.session.user), task.subject),
		doc=ext,
		message=reason,
		link=approval_link(ext),
	)
	return ext


def step_approvers(ext, task=None, cache: dict | None = None) -> list[str]:
	"""Who the request's current workflow step waits on, minus anyone on the task. `cache` (one
	dict for a whole list) keeps the people for each step and project, so a list of requests does
	not look them up again for every row (audit F-09). A request sent to a higher approver waits on
	the people with that role instead."""
	task = task or frappe.get_doc("Task", ext.task)
	if ext.get("needs_higher_approval"):
		return extension_rules.higher_approvers(ext, task)
	from anant.services.team import involved_users

	# separation of duties: nobody approves a request on a task they are on, or were on (audit F-18)
	exclude = {ext.requested_by, *involved_users(task)}
	key = (ext.get(extension_flow.STATE_FIELD), task.get("project"), task.get("company"))
	if cache is not None and key in cache:
		users = cache[key]
	else:
		users = [
			u for u in extension_flow.users_who_can_act(ext) if user_can_access_project(u, task.project, task.company)
		]
		if cache is not None:
			cache[key] = users
	return [u for u in users if u not in exclude]


def _step_for(user, ext, task, approve: bool = True):
	"""The workflow step `user` may take on the request now, and who they act for (None when it
	is their own role). A delegate takes the step of the person they cover for, never someone on
	the task."""

	from anant.services.team import is_involved

	task_ref = ext.task
	if ext.get("needs_higher_approval"):
		# decided alone by the rule's higher approver (or Administrator); the usual steps do not apply
		if extension_rules.is_higher_approver(user, ext, own_only=True):
			return HIGHER, None
		for row in delegations_to(user):
			if row.company and row.company != task.get("company"):
				continue
			if is_involved(task_ref, row.from_user):
				continue
			if extension_rules.is_higher_approver(row.from_user, ext, own_only=True):
				return HIGHER, row.from_user
		return None, None
	step = extension_flow.pick(ext, list(own_roles(user)), approve)
	if step or user == "Administrator":
		return step, None
	for row in delegations_to(user):
		if row.company and row.company != task.get("company"):
			continue
		if is_involved(task_ref, row.from_user):
			continue
		step = extension_flow.pick(ext, list(own_roles(row.from_user)), approve)
		if step:
			return step, row.from_user
	return None, None


# what _step_for answers for a request a higher approver decides alone
HIGHER = "higher approver"


def _lock(doctype: str, name: str):
	if not frappe.db.get_value(doctype, name, "name", for_update=True):
		frappe.throw(_("{0} {1} was not found.").format(_(doctype), name), frappe.DoesNotExistError)
	return frappe.get_doc(doctype, name)


@clears_acting_for
def decide_extension(name: str, approve: bool, notes: str | None = None, days: int | None = None):
	"""Approve or reject a request for more time. `days`: how many days the approver gives (the
	project manager or administrator decides it), up to the rule's most days; empty keeps what was
	asked."""
	ext = _lock("Anant Deadline Extension", name)
	if ext.status != "Waiting for approval":
		frappe.throw(_("This request is already closed."))
	task = frappe.get_doc("Task", ext.task)
	require_access(task)
	not_on_own_task(task, "approve a request on", frappe.PermissionError)
	if not approve and not (notes or "").strip():
		frappe.throw(_("Say why you are rejecting this request."))
	me = frappe.session.user
	frappe.flags.anant_acting_for = None
	step, boss = _step_for(me, ext, task, approve)
	if not step and me == "Administrator":
		step = extension_flow.pick(ext, [t.allowed for t in extension_flow.workflow().transitions], approve)
	if not step:
		if ext.get("needs_higher_approval"):
			frappe.throw(
				_("Only someone with the {0} role can decide this request.").format(ext.higher_approver_role),
				frappe.PermissionError,
			)
		frappe.throw(_("This step is waiting on someone else."), frappe.PermissionError)
	if approve and days not in (None, "", 0, "0"):
		_give_days(ext, cint(days), higher=bool(ext.get("needs_higher_approval")) or me == "Administrator")
	frappe.flags.anant_acting_for = boss
	ext.decision_notes = "\n".join(x for x in (ext.decision_notes, (notes or "").strip()) if x) or None
	if step == HIGHER:
		ext.decided_by = me
		extension_rules.decide_alone(ext, approve)
	else:
		if extension_flow._final_status(extension_flow.workflow(), step.next_state) != extension_flow.WAITING:
			ext.decided_by = me
		from anant.services.access import acting_roles

		with acting_roles(boss):
			extension_flow.run(ext, step)
	if ext.status == "Approved":
		old_end = get_datetime(task.exp_end_date) if task.exp_end_date else None
		new_end = get_datetime(ext.new_end_date)
		if old_end:
			new_end = new_end.replace(hour=old_end.hour, minute=old_end.minute, second=old_end.second)
			# the due date may have moved past the requested one since the request was made (a manager,
			# or Techo RCC's own time extension): more time never brings it back
			new_end = max(old_end, new_end)
		kept = bool(old_end and new_end == old_end)
		task.exp_end_date = new_end
		task.flags.anant_internal = True
		# saving the task moves the dates of tasks that depend on this one in the same save; those saves
		# carry no Anant flag of their own, so mark the approved extension for the whole request
		frappe.flags.anant_extension_in_progress = True
		try:
			task.save(ignore_permissions=True)
		finally:
			frappe.flags.anant_extension_in_progress = False
		activity.log(
			task,
			"Deadline extension",
			_("Approved until {0}; the due date had already moved to {1} and stays there").format(
				ext.new_end_date, getdate(new_end)
			)
			if kept
			else _("New due date {0}").format(ext.new_end_date),
			reference=ext,
		)
		activity.notify(team_users(task), _("More time approved on {0}").format(task.subject), doc=ext)
	elif ext.status == "Rejected":
		activity.log(task, "Deadline extension", _("Request for more time declined"), reference=ext)
		activity.notify(
			ext.requested_by, _("More time declined on {0}").format(task.subject), doc=ext, message=notes
		)
	else:
		activity.notify(
			step_approvers(ext, task) + ["Administrator"],
			_("{0} asks for more time on {1}").format(full_name(ext.requested_by), task.subject),
			doc=ext,
			link=approval_link(ext),
		)
	return ext


def _give_days(ext, days: int, higher: bool = False):
	"""The approver's number of days: the new due date is the current one plus `days`. Up to the
	rule's most days, unless a higher approver (or Administrator) decides."""
	if days < 1:
		frappe.throw(_("Give at least 1 day."))
	if cint(ext.max_days) and days > cint(ext.max_days) and not higher:
		frappe.throw(_("Up to {0} days can be given.").format(ext.max_days))
	start = getdate(ext.current_end_date) if ext.current_end_date else getdate(frappe.utils.today())
	ext.extra_days = days
	ext.new_end_date = frappe.utils.add_days(start, days)


def withdraw(doctype: str, name: str):
	if doctype not in ("Anant Deadline Extension", "Anant Collaboration Request", "Anant Handover"):
		frappe.throw(_("Unknown request type."))
	doc = _lock(doctype, name)
	if doctype == "Anant Handover" and doc.get("handover_type") == "Hand over":
		initiator = doc.get("decided_by") or doc.get("owner")
	else:
		owner_field = {
			"Anant Deadline Extension": "requested_by",
			"Anant Collaboration Request": "requested_by",
			"Anant Handover": "from_user",
		}[doctype]
		initiator = doc.get(owner_field)
	if initiator != frappe.session.user:
		frappe.throw(_("Only the person who asked can withdraw this."), frappe.PermissionError)
	if doc.status in ("Approved", "Accepted", "Done", "Rejected", "Declined", "Withdrawn"):
		frappe.throw(_("This request is already closed."))
	if doctype == "Anant Deadline Extension" and extension_flow.workflow():
		step = next(
			(t for t in extension_flow.transitions_for(doc, frappe.get_roles()) if t.action == extension_flow.WITHDRAW),
			None,
		)
		if not step:
			frappe.throw(_("This request cannot be withdrawn now."))
		extension_flow.run(doc, step)
		return doc
	doc.status = "Withdrawn"
	doc.save(ignore_permissions=True)
	if doctype == "Anant Collaboration Request":
		_revoke_invite(doc)
	return doc


# ================================================================ hand over and leave a task


def start_handover(
	task_name: str,
	handover_type: str,
	reason: str,
	to_user: str | None = None,
	checklist: list[dict] | None = None,
	from_user: str | None = None,
	instructions: str | None = None,
	files: list | None = None,
):
	"""Hand over (people with the "Nominate hand over" permission) or Leave this task (anyone on the task).

	Hand over: the nominator moves the task from its owner (or from_user) to to_user, with hand over
	instructions and documents or images. to_user accepts, and that completes it: the nominator is
	recorded as the decider, so there is no second approval.

	Leave this task: the person leaving gives a reason and ticks the exit checklist. It goes to a
	project manager, who picks the new owner when the person leaving owns the task.
	"""
	require_feature("enable_handover", "Hand over and leave a task")
	frappe.db.get_value("Task", task_name, "name", for_update=True)  # one request at a time
	task = get_task(task_name)
	require_access(task)
	me = frappe.session.user
	if handover_type == "Hand over":
		return _manager_handover(task, reason, to_user, from_user, instructions, files)
	if handover_type != "Leave this task":
		frappe.throw(_("Unknown request type."))
	if not is_member(task, me):
		frappe.throw(_("You are not one of this task's users."), frappe.PermissionError)
	if frappe.db.exists(
		"Anant Handover",
		{"task": task.name, "from_user": me, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
	):
		frappe.throw(_("You already have a hand over or leave request waiting on this task."))
	from anant.services import rules

	out = rules.check_leave(task, me)
	ho = frappe.new_doc("Anant Handover")
	ho.update({"handover_type": handover_type, "task": task.name, "from_user": me, "reason": reason})
	_record_rule(ho, out)
	# the checklist is the one in Anant Settings: every line has to be there and ticked, whatever
	# the screen sends
	required = [line.strip() for line in (get_settings().exit_checklist or "").splitlines() if line.strip()]
	ticked = {(r.get("item") or "").strip() for r in (checklist or []) if cint(r.get("done"))}
	for item in required:
		ho.append("checklist", {"item": item, "done": 1 if item in ticked else 0})
	if any(not r.done for r in ho.checklist):
		frappe.throw(_("Tick every item on the checklist before you leave the task."))
	# the owner's place has to be filled by a manager, so an owner always waits for approval
	owner_leaving = task_owner(task) == me
	ho.status = "Waiting for approval" if (owner_leaving or _needs_approval(task) or ho.rule_breaches) else "Done"
	ho.insert(ignore_permissions=True)
	activity.log(task, "Leave task", _("{0} started: {1}").format(_(handover_type), reason), reference=ho)
	if ho.status == "Waiting for approval":
		activity.notify(
			approvers_for(task, [me]),
			_("{0} wants to leave {1}").format(full_name(me), task.subject),
			doc=ho,
			message=reason,
			link=approval_link(ho),
		)
	else:
		_apply_handover(ho, task)
	return ho


def _attach_files(ho, files: list | None):
	"""Files the nominator uploaded for this hand over (private, not attached to anything yet)
	become the hand over's attachments, its documents and images."""
	ho.flags.anant_files = []
	for url in files or []:
		url = url.get("file_url") if isinstance(url, dict) else url
		name = frappe.db.get_value(
			"File", {"file_url": url, "owner": frappe.session.user, "is_folder": 0}, ["name", "file_name", "attached_to_name"], as_dict=True
		) if url else None
		if not name:
			frappe.throw(_("The file {0} was not found. Upload it again.").format(url or ""))
		if name.attached_to_name:
			frappe.throw(_("{0} is already attached to another record. Upload it again.").format(name.file_name))
		ho.flags.anant_files.append(url)


def _link_files(ho):
	for url in ho.flags.get("anant_files") or []:
		frappe.db.set_value(
			"File",
			{"file_url": url, "owner": ho.owner, "attached_to_name": ["is", "not set"]},
			{"attached_to_doctype": "Anant Handover", "attached_to_name": ho.name},
		)


def handover_files(name: str) -> list:
	"""A hand over's documents and images: the files attached to it."""
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Anant Handover", "attached_to_name": name, "is_folder": 0},
		fields=["file_url as file", "file_name"],
		order_by="creation asc",
	)


@clears_acting_for
def _manager_handover(task, reason, to_user, from_user, instructions=None, files=None):
	require_any_access(CAN_HANDOVER)
	check_delegation(task, CAN_HANDOVER)  # a delegate must be covered for this company
	me = frappe.session.user
	from_user = from_user or task_owner(task)
	if not from_user or not is_member(task, from_user):
		frappe.throw(_("Pick who hands the task over (one of its users)."))
	if not to_user:
		frappe.throw(_("Pick the new owner."))
	if to_user == from_user:
		frappe.throw(_("The new owner has to be someone else."))
	if not frappe.db.get_value("User", to_user, "enabled"):
		frappe.throw(_("{0} is not an active user.").format(to_user))
	if not user_can_access_project(to_user, task.project, task.company):
		frappe.throw(_("{0} cannot see this project.").format(full_name(to_user)))
	if frappe.db.exists(
		"Anant Handover",
		{"task": task.name, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
	):
		frappe.throw(_("A hand over or leave request is already waiting on this task."))
	from anant.services import rules

	out = rules.check_handover(task, instructions, files)
	ho = frappe.new_doc("Anant Handover")
	ho.update(
		{
			"handover_type": "Hand over",
			"task": task.name,
			"from_user": from_user,
			"to_user": to_user,
			"reason": reason,
			"instructions": (instructions or "").strip() or None,
			"decided_by": me,
			"decided_on": now_datetime(),
		}
	)
	_record_rule(ho, out)
	_attach_files(ho, files)
	# the new owner accepts, unless the nominator hands the task to themselves; a hand over past
	# a rule limit set to Require approval then waits for another project manager
	if to_user != me:
		ho.status = "Waiting for new owner"
	else:
		ho.status = "Waiting for approval" if ho.rule_breaches else "Done"
	ho.insert(ignore_permissions=True)
	_link_files(ho)
	# the new owner (and the person handing over) can open the hand over and its files
	for user in {to_user, from_user} - {me}:
		frappe.share.add_docshare("Anant Handover", ho.name, user, read=1, flags={"ignore_share_permission": True}, notify=0)
	activity.log(
		task,
		"Hand over",
		_("{0} started a hand over from {1} to {2}: {3}").format(
			full_name(me), full_name(from_user), full_name(to_user), reason
		),
		reference=ho,
	)
	if ho.status == "Done":
		_apply_handover(ho, task)
	elif ho.status == "Waiting for approval":
		activity.notify(
			approvers_for(task, [from_user, to_user]),
			_("Hand over of {0} needs your approval").format(task.subject),
			doc=ho,
			message=ho.rule_breaches,
			link=approval_link(ho),
		)
	else:
		activity.notify(
			to_user,
			_("{0} wants you to take over {1}").format(full_name(me), task.subject),
			doc=ho,
			message=reason,
			link=answer_link(ho),
		)
		activity.notify(
			from_user,
			_("{0} is handing {1} over to {2}").format(full_name(me), task.subject, full_name(to_user)),
			doc=ho,
			message=reason,
		)
	return ho


def _record_rule(doc, out):
	"""Keep the rule a request was checked against, and the limits that send it for approval."""
	if out:
		doc.applied_rule = out.rule.name
		doc.rule_breaches = out.summary() or None


def _needs_approval(task) -> bool:
	cs = company_settings(task.company)
	return bool(cs.handover_needs_approval) if cs else True


def respond_handover(name: str, accept: bool, notes: str | None = None):
	ho = _lock("Anant Handover", name)
	if ho.status != "Waiting for new owner":
		frappe.throw(_("This hand over is not waiting for an answer."))
	if ho.to_user != frappe.session.user:
		frappe.throw(_("Only {0} can answer this.").format(full_name(ho.to_user)), frappe.PermissionError)
	task = frappe.get_doc("Task", ho.task)
	ho.response_notes = notes
	if not accept:
		ho.status = "Declined"
		ho.save(ignore_permissions=True)
		activity.log(
			task, "Hand over", _("{0} declined to take over").format(full_name(ho.to_user)), reference=ho
		)
		activity.notify(
			[ho.from_user, ho.decided_by],
			_("{0} declined {1}").format(full_name(ho.to_user), task.subject),
			doc=ho,
			message=notes,
		)
		return ho
	ho.accepted_on = now_datetime()
	# a hand over is started by a project manager, so accepting completes it (unless it went past
	# a rule limit that requires approval)
	needs = bool(ho.get("rule_breaches")) or (not ho.decided_by and _needs_approval(task))
	ho.status = "Waiting for approval" if needs else "Done"
	if ho.status == "Done" and not ho.decided_by:
		ho.decided_on = now_datetime()
	ho.save(ignore_permissions=True)
	activity.log(task, "Hand over", _("{0} accepted").format(full_name(ho.to_user)), reference=ho)
	if ho.status == "Done":
		_apply_handover(ho, task)
	else:
		activity.notify(
			approvers_for(task, [ho.from_user, ho.to_user, ho.decided_by]),
			_("Hand over of {0} needs your approval").format(task.subject),
			doc=ho,
			link=approval_link(ho),
		)
	return ho


@clears_acting_for
def decide_handover(name: str, approve: bool, notes: str | None = None, to_user: str | None = None):
	"""A project manager approves or rejects a request. When the owner is leaving, the manager
	picks the new owner (to_user)."""
	require_any_access(CAN_DECIDE)
	ho = _lock("Anant Handover", name)
	if ho.status != "Waiting for approval":
		frappe.throw(_("This request is not waiting for approval."))
	if frappe.session.user in (ho.from_user, ho.to_user):
		frappe.throw(_("You cannot approve a hand over you are part of."))
	if ho.get("rule_breaches") and ho.handover_type == "Hand over" and ho.decided_by == frappe.session.user:
		frappe.throw(_("This hand over needs approval from someone other than the person who started it."))
	task = frappe.get_doc("Task", ho.task)
	require_access(task)
	not_on_own_task(task, "approve a request on", frappe.PermissionError)
	boss = check_delegation(task, CAN_DECIDE)
	if boss and boss in (ho.from_user, ho.to_user):
		frappe.throw(_("You cannot approve a hand over that the person you act for is part of."))
	if not approve and not (notes or "").strip():
		frappe.throw(_("Say why you are rejecting this request."))
	if approve and ho.handover_type == "Leave this task":
		owner_leaving = task_owner(task) == ho.from_user
		if to_user:
			if to_user == ho.from_user:
				frappe.throw(_("The new owner has to be someone else."))
			if not frappe.db.get_value("User", to_user, "enabled"):
				frappe.throw(_("{0} is not an active user.").format(to_user))
			if not user_can_access_project(to_user, task.project, task.company):
				frappe.throw(_("{0} cannot see this project.").format(full_name(to_user)))
			ho.to_user = to_user
		elif owner_leaving and not ho.to_user:
			frappe.throw(_("{0} owns this task. Pick the new owner before you approve.").format(full_name(ho.from_user)))
	ho.decided_by = frappe.session.user
	ho.decided_on = now_datetime()
	ho.response_notes = notes
	ho.status = "Done" if approve else "Rejected"
	ho.save(ignore_permissions=True)
	if approve:
		_apply_handover(ho, task)
	else:
		activity.log(task, "Hand over", _("Request rejected"), reference=ho)
		activity.notify(
			[ho.from_user, ho.to_user],
			_("Request on {0} rejected").format(task.subject),
			doc=ho,
			message=notes,
		)
	return ho


def _apply_handover(ho, task):
	share, receiver = 0, None
	if task_owner(task) == ho.from_user:
		transfer_owner(task, ho.from_user, ho.to_user, via="Hand over")
	else:
		row = next((r for r in task.anant_team if r.user == ho.from_user), None)
		share = flt(row.share) if row else 0
		gave = row.get("share_from") if row else None
		if ho.to_user and not is_member(task, ho.to_user):
			# the person taking their place gets the leaver's share, and gives it back to the same
			# person the leaver would have, if they leave in turn
			owner = task_owner(task)
			handed_out = [r for r in task.anant_team if r.get("share_from") == ho.from_user]
			remove_member(task, ho.from_user, give_share_to=owner)
			add_member(
				task, ho.to_user, share=share, via="Hand over", take_share_from=owner if share else None
			)
			new_row = next((r for r in task.anant_team if r.user == ho.to_user), None)
			if new_row is not None:
				new_row.share_from = gave if gave and is_member(task, gave) else None
			for r in handed_out:  # shares the leaver gave out now count as given by their replacement
				r.share_from = ho.to_user
		else:
			# leaving: the share goes back to whoever gave it (or to the person named)
			receiver = remove_member(task, ho.from_user, give_share_to=ho.to_user)
	task.flags.anant_internal = True
	task.save(ignore_permissions=True)
	kind = "Hand over" if ho.handover_type == "Hand over" else "Leave task"
	if ho.to_user:
		summary = _("{0} handed the task to {1}").format(full_name(ho.from_user), full_name(ho.to_user))
	elif share and receiver:
		summary = _("{0} left the task. Their {1}% share went back to {2}.").format(
			full_name(ho.from_user), pct(share), full_name(receiver)
		)
	else:
		summary = _("{0} left the task").format(full_name(ho.from_user))
	activity.log(task, kind, summary, reference=ho)
	activity.log(task, "Team change", summary, reference=ho)
	activity.notify(team_users(task) + [ho.from_user], summary, doc=task)


# ================================================================ collaboration


HELP_PENDING = ("Waiting for approval", "Waiting for answer")


def _is_manager(user: str | None = None, company: str | None = None) -> bool:
	user = user or frappe.session.user
	return (
		user == "Administrator"
		or has_access(CAN_DECIDE, user, company=company)
		or has_access(CAN_SETUP, user, own_only=True)
	)


def pending_offers(task_name: str, giver: str, exclude: str | None = None) -> float:
	"""Share already offered by `giver` in collaboration requests on this task that are still open."""
	rows = frappe.get_all(
		"Anant Collaboration Request",
		filters={"task": task_name, "status": ["in", HELP_PENDING], "share_giver": giver},
		fields=["name", "share_offered"],
	)
	return sum(flt(r.share_offered) for r in rows if r.name != exclude)


def ask_for_help(
	task_name: str, ask_user: str, reason: str, share_offered: float = 0, department: str | None = None
):
	"""Ask someone to join the task users as a collaborator.

	Anyone on the team may ask, and so may a project manager who is not on it. The share offered
	comes from the person asking (or, for a manager not on the team, from the task owner) and is
	held back while the request is open, so the same share cannot be offered twice. Someone who
	cannot see the project yet needs a manager's approval first, unless a manager asked.
	"""
	require_feature("enable_collaboration", "Collaboration")
	frappe.db.get_value("Task", task_name, "name", for_update=True)  # shares offered one at a time
	task = get_task(task_name)
	require_access(task)
	me = frappe.session.user
	member = is_member(task, me)
	manager = _is_manager(me, task.get("company"))
	if not member and not manager:
		frappe.throw(_("Only the task users or a project manager can request collaboration."), frappe.PermissionError)
	if not ask_user or not frappe.db.exists("User", {"name": ask_user, "enabled": 1}):
		frappe.throw(_("Pick someone to ask."))
	if ask_user == me:
		frappe.throw(_("Pick someone other than yourself."))
	if is_member(task, ask_user):
		frappe.throw(_("{0} is already one of the task users.").format(full_name(ask_user)))
	if frappe.db.exists(
		"Anant Collaboration Request", {"task": task.name, "ask_user": ask_user, "status": ["in", HELP_PENDING]}
	):
		frappe.throw(_("{0} has already been asked to collaborate on this task.").format(full_name(ask_user)))
	share_offered = flt(share_offered)
	if share_offered < 0:
		frappe.throw(_("A share of work cannot be below zero."))
	giver = me if member else (task_owner(task) if share_offered else None)
	if share_offered:
		if not giver:
			frappe.throw(_("This task has no owner to take the share from."))
		row = next((r for r in task.anant_team if r.user == giver), None)
		free = flt(row.share if row else 0) - pending_offers(task.name, giver)
		if share_offered > free + 0.001:
			frappe.throw(
				_("{0} can offer at most {1}% now (the rest is already offered in open collaboration requests).").format(
					_("You") if giver == me else full_name(giver), flt(max(free, 0), 2)
				)
			)
	from anant.services.access import user_can_access_company

	if not user_can_access_company(ask_user, task.company):
		frappe.throw(_("{0} works in another company and cannot join this task.").format(full_name(ask_user)))
	can_see = user_can_access_project(ask_user, task.project, task.company)
	from anant.services import rules

	out = rules.check_collaboration(task, me, share_offered)
	needs_approval = (not can_see and not manager) or bool(out and out.approval)
	req = frappe.new_doc("Anant Collaboration Request")
	req.update(
		{
			"task": task.name,
			"requested_by": me,
			"ask_user": ask_user,
			"department": department,
			"reason": reason,
			"share_offered": share_offered,
			"share_giver": giver,
			"status": "Waiting for approval" if needs_approval else "Waiting for answer",
		}
	)
	_record_rule(req, out)
	if not can_see and manager and not needs_approval:
		req.approved_by = me
		req.approved_on = now_datetime()
	req.insert(ignore_permissions=True)
	if not needs_approval:
		_let_invitee_in(task, ask_user, req)
	activity.log(task, "Collaboration", _("Asked {0} to collaborate").format(full_name(ask_user)), reference=req)
	if needs_approval:
		activity.notify(
			approvers_for(task, [me]),
			(
				_("{0} wants {1} to collaborate on {2}. It exceeds a rule limit ({3}), so it needs your approval.").format(
					full_name(me), full_name(ask_user), task.subject, req.rule_breaches
				)
				if req.rule_breaches
				else _("{0} wants {1} to collaborate on {2}. {1} cannot see the project yet, so this needs your approval.").format(
					full_name(me), full_name(ask_user), task.subject
				)
			),
			doc=req,
			message=reason,
			link=approval_link(req),
		)
	else:
		activity.notify(
			ask_user,
			_("{0} asks you to collaborate on {1}").format(full_name(me), task.subject),
			doc=req,
			message=reason,
			link=answer_link(req),
		)
	if share_offered and giver and giver != me:
		# a manager offered the Task Owner's share: the owner hears it from Anant, not later
		activity.notify(
			giver,
			_("{0} asked {1} to collaborate on {2}, offering {3}% of your share").format(
				full_name(me), full_name(ask_user), task.subject, pct(share_offered)
			),
			doc=req,
			message=reason,
		)
	return req


def _let_invitee_in(task, user: str, req):
	"""While the person decides: read access to this task only."""
	share_read(task.name, user, "Invitation", req)


def _revoke_invite(req):
	"""A declined or withdrawn invitation takes back the task share it gave (unless the person
	has another reason to see the task)."""
	from anant.services.team import release

	release(req.task, "Invitation", req)


def _let_collaborator_in(task, user: str):
	"""Once they accept: the project too, when User Permissions limit them to some projects."""
	if task.project and not user_can_access_project(user, task.project, task.company):
		from frappe.core.doctype.user_permission.user_permission import get_user_permissions

		limited = get_user_permissions(user).get("Project")
		if limited and not frappe.db.exists(
			"User Permission", {"user": user, "allow": "Project", "for_value": task.project}
		):
			frappe.get_doc(
				{
					"doctype": "User Permission",
					"user": user,
					"allow": "Project",
					"for_value": task.project,
					"apply_to_all_doctypes": 1,
				}
			).insert(ignore_permissions=True)


@clears_acting_for
def decide_help(name: str, approve: bool, notes: str | None = None):
	"""A manager lets someone who cannot see the project be asked to collaborate (or not)."""
	require_any_access(CAN_DECIDE)
	req = _lock("Anant Collaboration Request", name)
	if req.status != "Waiting for approval":
		frappe.throw(_("This request is not waiting for approval."))
	me = frappe.session.user
	if me in (req.requested_by, req.ask_user):
		frappe.throw(_("You cannot approve a collaboration request you are part of."))
	task = frappe.get_doc("Task", req.task)
	require_access(task)
	not_on_own_task(task, "approve a request on", frappe.PermissionError)
	boss = check_delegation(task, CAN_DECIDE)
	if boss and boss in (req.requested_by, req.ask_user):
		frappe.throw(_("You cannot approve a collaboration request that the person you act for is part of."))
	if not approve and not (notes or "").strip():
		frappe.throw(_("Say why you are rejecting this request."))
	req.approved_by = me
	req.approved_on = now_datetime()
	req.response_notes = notes
	req.status = "Waiting for answer" if approve else "Declined"
	req.save(ignore_permissions=True)
	if approve:
		_let_invitee_in(task, req.ask_user, req)
		activity.log(task, "Collaboration", _("Collaboration with {0} approved").format(full_name(req.ask_user)), reference=req)
		activity.notify(
			req.ask_user,
			_("{0} asks you to collaborate on {1}").format(full_name(req.requested_by), task.subject),
			doc=req,
			message=req.reason,
			link=answer_link(req),
		)
	else:
		activity.log(task, "Collaboration", _("Collaboration with {0} not approved").format(full_name(req.ask_user)), reference=req)
	activity.notify(
		req.requested_by,
		_("Your collaboration request on {0} was approved").format(task.subject)
		if approve
		else _("Your collaboration request on {0} was not approved").format(task.subject),
		doc=req,
		message=notes,
	)
	giver = req.get("share_giver")
	if not approve and giver and flt(req.share_offered) and giver != req.requested_by:
		activity.notify(
			giver,
			_("A collaboration request on {0} was not approved. Your {1}% share stays with you.").format(
				task.subject, pct(req.share_offered)
			),
			doc=req,
			message=notes,
		)
	return req


def respond_help(name: str, accept: bool, notes: str | None = None):
	req = _lock("Anant Collaboration Request", name)
	if req.status != "Waiting for answer":
		frappe.throw(_("This request is already answered."))
	if req.ask_user != frappe.session.user:
		frappe.throw(_("This request was sent to someone else."), frappe.PermissionError)
	frappe.db.get_value("Task", req.task, "name", for_update=True)
	task = frappe.get_doc("Task", req.task)
	giver = None
	if accept:
		if task.get("anant_stage") in CLOSED_STAGES or task.get("status") in ("Completed", "Cancelled"):
			frappe.throw(_("This task is already closed."))
		if is_member(task, req.ask_user):
			frappe.throw(_("{0} is already one of the task users.").format(full_name(req.ask_user)))
		if flt(req.share_offered):
			giver = req.get("share_giver") or (req.requested_by if is_member(task, req.requested_by) else None)
			if not giver or not is_member(task, giver):
				frappe.throw(
					_("The person who offered this share is no longer on the task. Ask for a new collaboration request.")
				)
			giver_row = next((r for r in task.anant_team if r.user == giver), None)
			if flt(giver_row.share if giver_row else 0) + 0.001 < flt(req.share_offered):
				frappe.throw(
					_("{0} no longer has enough share on this task to cover this request.").format(full_name(giver))
				)
	req.responded_on = now_datetime()
	req.response_notes = notes
	req.status = "Accepted" if accept else "Declined"
	req.save(ignore_permissions=True)
	if accept:
		add_member(
			task,
			req.ask_user,
			share=flt(req.share_offered),
			via="Collaboration",
			take_share_from=giver if flt(req.share_offered) else None,
		)
		task.flags.anant_internal = True
		task.save(ignore_permissions=True)
		_let_collaborator_in(task, req.ask_user)
		_revoke_invite(req)  # the invitation's share record goes; their team share stays
		activity.log(
			task, "Team change", _("{0} joined as a collaborator").format(full_name(req.ask_user)), reference=req
		)
	else:
		_revoke_invite(req)
	activity.log(
		task,
		"Collaboration",
		_("{0} {1} the collaboration request").format(
			full_name(req.ask_user), _("accepted") if accept else _("declined")
		),
		reference=req,
	)
	_tell_about_answer(req, task, accept, notes)
	return req


def _tell_about_answer(req, task, accept: bool, notes: str | None):
	"""After the invitee answers: the person who asked, the person whose share was offered (when that
	is someone else, such as the Task Owner for a manager's request), then the project managers.
	Each gets one notification, worded for them."""
	who, subject = full_name(req.ask_user), task.subject
	share = flt(req.share_offered)
	activity.notify(
		req.requested_by,
		_("{0} accepted your collaboration request on {1}").format(who, subject)
		if accept
		else _("{0} declined your collaboration request on {1}").format(who, subject),
		doc=req,
		message=notes,
	)
	giver = req.get("share_giver")
	told = [req.requested_by]
	if giver and share and giver != req.requested_by:
		activity.notify(
			giver,
			_("{0} joined {1} with {2}% of your share").format(who, subject, pct(share))
			if accept
			else _("{0} declined to join {1}. Your {2}% share stays with you.").format(who, subject, pct(share)),
			doc=req,
			message=notes,
		)
		told.append(giver)
	activity.notify(
		deciders_for(task, told),
		_("{0} accepted {1}'s collaboration request on {2}").format(who, full_name(req.requested_by), subject)
		if accept
		else _("{0} declined {1}'s collaboration request on {2}").format(who, full_name(req.requested_by), subject),
		doc=req,
		message=notes,
	)


def pending_for(user: str | None = None) -> list[dict]:
	"""Everything waiting on this user's answer, for My Work and Approvals."""
	user = user or frappe.session.user
	out = []
	for r in frappe.get_all(
		"Anant Collaboration Request",
		filters={"ask_user": user, "status": "Waiting for answer"},
		fields=["name", "task", "task_subject", "requested_by", "reason", "share_offered", "creation"],
	):
		r.update(
			kind="help", title=_("Collaboration on {0}").format(r.task_subject), from_name=full_name(r.requested_by)
		)
		out.append(r)
	for r in frappe.get_all(
		"Anant Handover",
		filters={"to_user": user, "status": "Waiting for new owner"},
		fields=["name", "task", "task_subject", "from_user", "reason", "instructions", "handover_type", "creation", "decided_by"],
	):
		r.update(
			kind="handover",
			title=_("Take over {0}").format(r.task_subject),
			from_name=full_name(r.from_user),
			nominated_by=full_name(r.decided_by) if r.decided_by else None,
			files=handover_files(r.name),
		)
		out.append(r)
	for r in frappe.get_all(
		"Anant Delegation",
		filters={"to_user": user, "active": 1, "status": "Waiting for answer"},
		fields=["name", "from_user", "from_date", "to_date", "company", "reason", "creation"],
	):
		r.update(
			kind="delegation",
			title=_("Act for {0} while they are away").format(full_name(r.from_user)),
			from_name=full_name(r.from_user),
			note=_("{0} to {1}").format(r.from_date, r.to_date) + (f" · {r.company}" if r.company else ""),
		)
		out.append(r)
	out.sort(key=lambda r: str(r.get("creation") or ""), reverse=True)  # newest first
	return out


def _can_see(user, row) -> bool:
	return user_can_access_project(user, row.get("project"), row.get("company"))


def approvals_for(user: str | None = None) -> list[dict]:
	"""Requests waiting on a decision from this user (Approvals screen), with what they need to
	decide: dates, people, checklist, share and evidence. Limited to projects and companies the
	user may see."""
	user = user or frappe.session.user
	out = []
	# tasks the user is or was on: nobody decides on those (separation of duties, audit F-18)
	mine = set()
	if user != "Administrator":
		mine = set(
			frappe.get_all("Anant Task Member", filters={"parenttype": "Task", "user": user}, pluck="parent")
		)
		for t in frappe.get_all(
			"Task", filters={"anant_former_members": ["like", f"%{user}%"]}, fields=["name", "anant_former_members"]
		):
			if user in (t.anant_former_members or "").splitlines():
				mine.add(t.name)
	# every open request is read (a few fields), then filtered, so none is cut off before the
	# filter (audit F-17); only the ones this person may see are loaded in full
	dep_graph = None
	for row in frappe.get_all(
		"Anant Deadline Extension",
		filters={"status": "Waiting for approval"},
		fields=["name", "task", "project", "company"],
		order_by="creation desc",
		limit=0,
	):
		if row.task in mine or not _can_see(user, row):
			continue
		ext = frappe.get_doc("Anant Deadline Extension", row.name)
		task_row = frappe._dict(name=ext.task, company=ext.company)
		step, boss = _step_for(user, ext, task_row)
		if step or user == "Administrator":
			if dep_graph is None:
				dep_graph = extension_rules.load_open_dependency_graph()
			out.append(
				{
					"kind": "extension",
					"actionable": 1,
					"acting_for": boss,
					"acting_for_name": full_name(boss),
					"name": ext.name,
					"task": ext.task,
					"task_subject": ext.task_subject,
					"project": ext.project,
					"company": ext.company,
					"from_user": ext.requested_by,
					"from_name": full_name(ext.requested_by),
					"reason": ext.reason,
					"extra_days": ext.extra_days,
					"current_end_date": ext.current_end_date,
					"new_end_date": ext.new_end_date,
					"evidence": ext.evidence,
					"step": ext.get(extension_flow.STATE_FIELD) or "",
					"step_label": _("Higher approver ({0})").format(_(ext.higher_approver_role))
					if ext.get("needs_higher_approval")
					else extension_flow.step_label(ext),
					"asked_days": ext.get("asked_days") or ext.extra_days,
					"max_days": cint(ext.get("max_days")),
					"rule": ext.get("extension_rule"),
					"applied_rule": ext.get("extension_rule"),
					"needs_higher_approval": cint(ext.get("needs_higher_approval")),
					"rule_breaches": ext.get("rule_breaches"),
					"cascade": extension_rules.cascade_impact(ext.task, cint(ext.extra_days), graph=dep_graph),
					"status": ext.status,
					"creation": ext.creation,
				}
			)
	own_decide = user == "Administrator" or has_access(CAN_DECIDE, user, own_only=True)
	if has_access(CAN_DECIDE, user):
		handovers = frappe.get_all(
			"Anant Handover",
			filters={"status": "Waiting for approval"},
			fields=[
				"name",
				"task",
				"task_subject",
				"project",
				"company",
				"from_user",
				"to_user",
				"reason",
				"handover_type",
				"status",
				"creation",
				"decided_by",
				"applied_rule",
				"rule_breaches",
			],
			order_by="creation desc",
			limit=0,
		)
		names = [h.task for h in handovers] or [""]
		owner_of = dict(
			frappe.get_all(
				"Anant Task Member",
				filters={"parenttype": "Task", "parent": ["in", names], "member_role": "Owner"},
				fields=["parent", "user"],
				as_list=True,
			)
		)
		checklists = {}
		for item in frappe.get_all(
			"Anant Exit Checklist Item",
			filters={"parenttype": "Anant Handover", "parent": ["in", [h.name for h in handovers] or [""]]},
			fields=["parent", "item", "done"],
			order_by="idx asc",
		):
			checklists.setdefault(item.parent, []).append({"item": item.item, "done": item.done})
		for ho in handovers:
			if user in (ho.from_user, ho.to_user) or ho.task in mine or not _can_see(user, ho):
				continue
			if ho.rule_breaches and ho.handover_type == "Hand over" and ho.decided_by == user:
				continue  # past a rule limit: someone other than the person who started it approves
			boss = None if own_decide else acting_for(CAN_DECIDE, ho.company, user)
			if not own_decide and (not boss or boss in (ho.from_user, ho.to_user)):
				continue
			owner = owner_of.get(ho.task)
			ho.update(
				kind="handover" if ho.handover_type == "Hand over" else "leave",
				actionable=1,
				needs_new_owner=1 if (ho.handover_type == "Leave this task" and owner == ho.from_user) else 0,
				acting_for=boss,
				acting_for_name=full_name(boss),
				from_name=full_name(ho.from_user),
				to_name=full_name(ho.to_user),
				checklist=checklists.get(ho.name, []),
			)
			out.append(ho)
		for req in frappe.get_all(
			"Anant Collaboration Request",
			filters={"status": ["in", HELP_PENDING]},
			fields=[
				"name",
				"task",
				"task_subject",
				"project",
				"company",
				"requested_by",
				"ask_user",
				"reason",
				"share_offered",
				"status",
				"creation",
				"applied_rule",
				"rule_breaches",
			],
			order_by="creation desc",
			limit=0,
		):
			if req.task in mine or not _can_see(user, req):
				continue
			boss = None if own_decide else acting_for(CAN_DECIDE, req.company, user)
			if not own_decide and (not boss or boss in (req.requested_by, req.ask_user)):
				continue
			waiting_on_me = req.status == "Waiting for approval" and user not in (req.requested_by, req.ask_user)
			req.update(
				kind="help" if waiting_on_me else "help_info",
				actionable=1 if waiting_on_me else 0,
				from_user=req.requested_by,
				from_name=full_name(req.requested_by),
				to_user=req.ask_user,
				to_name=full_name(req.ask_user),
				acting_for=boss,
				acting_for_name=full_name(boss),
			)
			out.append(req)
	from anant.services import sla

	sla.annotate(out, None, "creation")
	return sorted(out, key=lambda r: str(r.get("creation")), reverse=True)  # newest first
