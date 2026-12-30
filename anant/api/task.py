"""Endpoints behind the Anant panel on the Task form and the action screens.

Every method checks access before it does anything and accepts only the HTTP method it needs.
"""

import frappe
from frappe import _

from anant.constants import (
	CAN_ASSIGN,
	CAN_DECIDE,
	CAN_HANDOVER,
	CAN_MANAGE_QUALITY,
	CAN_MANAGE_SAFETY,
	CAN_QUALITY,
	CAN_REVIEW,
	CAN_SAFETY,
	CAN_SETUP,
	CHECK_DOCTYPES,
	FEATURES,
	MANAGE_CHECK,
	RESULT_CHECK_STATUSES,
	STAGE_CANCELLED,
)
from anant.services import checks, connected_apps, requests, reviews, templates, workflows
from anant.services.access import (
	access_list,
	clear_action_flags,
	has_access,
	require_access,
	require_any_access,
)
from anant.services.common import full_name, get_task, per_user_limit
from anant.services.settings import (
	get_settings,
	requires_feature,  # noqa: E402
)
from anant.services.team import is_member, task_owner


@frappe.whitelist(methods=["GET"])
def panel(task: str):
	"""Everything the Task form needs to draw Anant's stage track, team, reviews and checks."""
	doc = get_task(task)
	require_access(doc)
	settings = get_settings()
	me = frappe.session.user
	rounds = frappe.get_all(
		"Anant Review Round",
		filters={"task": doc.name},
		fields=[
			"name",
			"round_no",
			"status",
			"submitted_by",
			"submitted_on",
			"submission_notes",
			"reviewer",
			"recommendation",
			"reviewer_notes",
			"decided_by",
			"decision",
			"decided_on",
			"decision_notes",
		],
		order_by="round_no desc",
	)
	from anant.services import levels

	wf_map = workflows.get_map(doc.company)
	steps_by_round = {}
	for st in frappe.get_all(
		"Anant Review Step",
		filters={"parenttype": "Anant Review Round", "parent": ["in", [r.name for r in rounds] or [""]]},
		fields=["parent", "level", "level_label", "workflow_state", "role", "action", "outcome", "by_user", "acting_for", "on", "notes"],
		order_by="idx asc",
	):
		steps_by_round.setdefault(st.parent, []).append(st)
	review_level = None
	for r in rounds:
		r.submitted_by_name = full_name(r.submitted_by)
		r.reviewer_name = full_name(r.reviewer)
		r.decided_by_name = full_name(r.decided_by)
		rnd = frappe._dict(name=r.name, task=doc.name, steps=steps_by_round.get(r.name, []))
		is_open = r.status in reviews.OPEN
		view = levels.round_view(
			rnd, doc, wf_map, levels.actions_for(doc, wf_map) if is_open and levels.is_multi(wf_map) else []
		)
		r.steps = view["steps"]
		if is_open:
			review_level = view
	check_rows = []
	on_team = me != "Administrator" and is_member(doc, me)  # nobody records a check on their own task
	for kind, doctype in CHECK_DOCTYPES.items():
		for c in frappe.get_all(
			doctype,
			filters={"task": doc.name, "status": ["!=", "Cancelled"]},
			fields=[
				"name",
				"template",
				"status",
				"inspector",
				"due_date",
				"checked_on",
				"recheck_of",
				"quality_action",
			]
			+ (["stop_work"] if kind == "Safety" else []),
			order_by="creation desc",
		):
			c.kind = kind
			c.doctype = doctype
			c.inspector_name = full_name(c.inspector)
			c.can_record = c.status in ("Open", "Postponed") and checks.can_record(c) and not on_team
			c.can_manage = checks.can_manage(kind, company=doc.company)
			check_rows.append(c)
	# follow-up on failed and stopped checks, right on the task (not only in recent results)
	reopened = {c.recheck_of for c in check_rows if c.recheck_of and c.status in ("Planned", "Open", "Postponed")}
	for c in check_rows:
		kind_needs = (checks.INSPECT[c.kind], CAN_DECIDE, MANAGE_CHECK[c.kind])
		may_follow = c.status == "Failed" and not on_team and any(has_access(d) for d in kind_needs)
		c.can_recheck = may_follow and c.name not in reopened
		# a re-check being open does not stop anyone raising the corrective action
		c.can_raise_action = may_follow and not c.quality_action
		c.can_stop = (
			c.kind == "Safety"
			and c.status not in checks.CLOSED
			and not c.get("stop_work")
			and not on_team
			and (has_access(CAN_SAFETY) or has_access(MANAGE_CHECK["Safety"]))
		)
	team = [
		{
			"user": r.user,
			"name": r.full_name or full_name(r.user),
			"member_role": r.member_role,
			"share": r.share,
			"joined_on": r.joined_on,
			"joined_via": r.joined_via,
			"image": frappe.db.get_value("User", r.user, "user_image"),
		}
		for r in doc.anant_team
	]
	open_requests = {
		"extension": frappe.db.get_value(
			"Anant Deadline Extension",
			{"task": doc.name, "status": "Waiting for approval"},
			["name", "new_end_date", "extra_days", "workflow_state", "requested_by"],
			as_dict=True,
		),
		"handover": frappe.db.get_value(
			"Anant Handover",
			{"task": doc.name, "status": ["in", ["Waiting for new owner", "Waiting for approval"]]},
			["name", "handover_type", "to_user", "status", "from_user"],
			as_dict=True,
		),
	}
	can_decide = has_access(CAN_DECIDE, company=doc.company)
	manage = {kind: checks.can_manage(kind, company=doc.company) for kind in CHECK_DOCTYPES}
	if checks.hide_inspector(doc):
		for c in check_rows:
			c.inspector = None
			c.inspector_name = _("Assigned Inspector")
	from anant.events.task import dependency_links

	deps = dependency_links([doc.name]).get(doc.name) or {"waits_for": [], "needed_by": []}
	return {
		"task": doc.name,
		"subject": doc.subject,
		"project": doc.project,
		"company": doc.company,
		"priority": doc.priority,
		"exp_start_date": doc.exp_start_date,
		"exp_end_date": doc.exp_end_date,
		"rework_count": doc.get("anant_rework_count") or 0,
		"amendment_remarks": reviews.amendment_remarks(doc),
		"remarks_field": reviews._remarks_field(),
		"blocked_by": [d for d in deps["waits_for"] if not d["done"]],
		"waits_for": deps["waits_for"],
		"needed_by": deps["needed_by"],
		"has_owner": bool(task_owner(doc)),
		"can_decide": can_decide,
		"can_handover": has_access(CAN_HANDOVER),
		"is_admin": me == "Administrator" or has_access(CAN_SETUP),
		"can_manage_checks": manage,
		"stage": doc.anant_stage,
		"workflow_state": workflows.task_state(doc),
		"display_state": workflows.task_display_state(doc),
		"states": workflows.states_meta(doc.company),
		"has_map": bool(wf_map),
		"transitions": workflows.transitions_for(doc),
		"team": team,
		"is_member": is_member(doc, me),
		"is_owner": task_owner(doc) == me,
		"rounds": rounds,
		"review_level": review_level,
		"feedback": levels.feedback(doc) if doc.anant_stage in ("In review", "Changes needed") else None,
		"checks": check_rows,
		"stopped_by": checks.stopping_check(doc.name),
		"site_alerts": connected_apps.site_alerts(doc),
		"points": connected_apps.eps_points(task=doc),
		"open_requests": open_requests,
		"access": access_list(),
		"features": {k: bool(settings.get(k)) for k in FEATURES},
		"templates": [
			{"name": t.name, "check_type": t.check_type}
			for t in templates.templates([k for k, ok in manage.items() if ok])
		],
		"exit_checklist": [
			line.strip() for line in (settings.exit_checklist or "").splitlines() if line.strip()
		],
	}


@frappe.whitelist(methods=["GET"])
def allowed_steps(task: str) -> list[str]:
	"""Names of the workflow steps the signed-in user may take on this task now (for the
	Actions menu of the standard Task form)."""
	doc = get_task(task)
	return [t["action"] for t in workflows.transitions_for(doc)]


@frappe.whitelist(methods=["POST"])
def move(task: str, action: str, notes: str | None = None):
	"""Apply a workflow action. notes are kept on the review round the move opens.

	On a site with no active Task workflow, the action is one of Anant's own steps (Start, Submit
	for Review, Approve, ...) and moves the task's stage and status.
	"""
	# read is enough here: the workflow (or Anant's own steps) decides who may take each step
	doc = get_task(task)
	require_access(doc)
	wf_name = frappe.get_all(
		"Workflow", filters={"document_type": "Task", "is_active": 1}, pluck="name", limit=1
	)
	if wf_name and workflows.broken_conditions(frappe.get_cached_doc("Workflow", wf_name[0])):
		frappe.throw(
			_(
				"The active task workflow '{0}' has transitions that refer to records no longer available "
				"on this site, so tasks cannot progress. An Anant administrator can resolve this in Anant "
				"Settings > Workflows: select 'Create Working Copy', verify its status categories and enable it."
			).format(wf_name[0]),
			title=_("Working Copy Required"),
		)
	if workflows.state_field():
		step = next((t for t in workflows.transitions_for(doc) if t["action"] == action), None)
		if not step:
			frappe.throw(_("You are not permitted to perform '{0}' on this task.").format(_(action)), frappe.PermissionError)
	else:
		doc.check_permission("write")  # Anant's own steps save the task directly
		step = workflows.no_workflow_step(doc, action)
	from anant.services import levels

	wf_map = workflows.get_map(doc.company)
	rnd = reviews.open_round(doc.name)
	if (
		rnd
		and step
		and step["stage"] != STAGE_CANCELLED
		and levels.is_multi(wf_map)
		and levels.level_row(doc, wf_map) is not None
	):
		# at a review level: the step is kept on the review round, with its reason
		levels.act(rnd, action, notes)
		return {"stage": frappe.db.get_value("Task", doc.name, "anant_stage")}
	sends_back = bool(step.get("needs_reason")) if step else workflows.needs_reason(action, None)
	if sends_back and not (notes or "").strip():
		frappe.throw(workflows.reason_needed_message(action), title=_("Reason Required"))
	frappe.flags.anant_submission_notes = None if sends_back else (notes or None)
	try:
		if sends_back:
			reviews.write_amendment_remarks(doc, notes)
		if workflows.state_field():
			workflows.run_step(doc.name, action)
		else:
			workflows.apply_to_stage(doc, step["stage"])
	finally:
		clear_action_flags()
	return {"stage": frappe.db.get_value("Task", doc.name, "anant_stage")}


# ---------------------------------------------------------------- reviews


@frappe.whitelist(methods=["GET"])
def review_queue():
	from anant.services import levels
	from anant.services.access import require_any_access

	if not reviews._review_roles(frappe.session.user)[1]:
		require_any_access(CAN_REVIEW, CAN_DECIDE)
	return {
		"rounds": reviews.queue(),
		"has_workflow": bool(workflows.state_field()),
		"waiting_steps": levels.waiting_steps(),
		"can_decide": has_access(CAN_DECIDE),
		"can_recommend": has_access(CAN_REVIEW),
	}


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_reviews")
def review_action(round_name: str, action: str, notes: str | None = None):
	"""Take a workflow step at the task's current review level (multi-level review chains)."""
	from anant.services import levels

	return levels.act(round_name, action, notes).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_reviews")
def recommend(round_name: str, recommendation: str, notes: str | None = None):
	return reviews.recommend(round_name, recommendation, notes).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_reviews")
def decide(round_name: str, decision: str, notes: str | None = None):
	return reviews.decide(round_name, decision, notes).as_dict()


# ---------------------------------------------------------------- checks


def _check_doctype(kind_or_doctype: str) -> str:
	"""The inspection doctype, once its kind of inspection is known to be switched on."""
	from anant.services.settings import require_check_feature

	if kind_or_doctype in CHECK_DOCTYPES:
		require_check_feature(kind_or_doctype)
		return CHECK_DOCTYPES[kind_or_doctype]
	if kind_or_doctype in CHECK_DOCTYPES.values():
		require_check_feature(checks.kind_of(kind_or_doctype))
		return kind_or_doctype
	frappe.throw(_("Unknown inspection type."))


@frappe.whitelist(methods=["GET"])
def check_list(kind: str):
	from anant.services.access import require_any_access

	_check_doctype(kind)
	key = CAN_QUALITY if kind == "Quality" else CAN_SAFETY
	require_any_access(key, CAN_DECIDE, MANAGE_CHECK[kind])
	manager = checks.can_manage(kind)
	include_all = True  # anyone with the permission may carry out any open check on projects they can see
	out = checks.inspector_list(kind, include_all=include_all, include_planned=manager)
	from anant.services import sla

	sla.annotate(out["open"], CHECK_DOCTYPES[kind], "opened_on")
	out["templates"] = len(templates.templates([kind]))
	out["can_manage"] = manager
	out["can_edit_templates"] = bool(frappe.has_permission(templates.TEMPLATE, "create"))
	return out


@frappe.whitelist(methods=["POST"])
def open_check_now(doctype: str, name: str):
	check = checks.open_planned(_check_doctype(doctype), name)
	return {"name": check.name, "inspector": check.inspector, "inspector_name": full_name(check.inspector)}


@frappe.whitelist(methods=["GET"])
def check_detail(doctype: str, name: str):
	doctype = _check_doctype(doctype)
	doc = frappe.get_doc(doctype, name)
	kind = checks.kind_of(doctype)
	# Anant permissions can come from roles that cannot read the check doctypes, so the Anant
	# permission decides here, as on the check screens
	if not (
		doc.inspector == frappe.session.user
		or checks.can_record(doc)
		or checks.can_manage(kind)
		or doc.has_permission("read")
	):
		frappe.throw(_("Not Permitted"), frappe.PermissionError)
	task = frappe.get_doc("Task", doc.task)
	require_access(task)
	out = _check_view(doc)
	out.inspector_name = full_name(doc.inspector)
	if doc.recheck_of:
		out.previous = _check_view(frappe.get_doc(doctype, doc.recheck_of))
	if checks.hide_inspector(task):
		out.inspector_name = _("Assigned Inspector")
		# who saved the check is its inspector too, so the record's own user fields go as well
		for d in [out, out.get("previous")]:
			if not d:
				continue
			for field in ("inspector", "stopped_by", "owner", "modified_by"):
				d.pop(field, None)
	return out


def _check_view(doc):
	"""An inspection for the screens, its readings in the words the screens use."""
	out = doc.as_dict()
	out.readings = [templates.point_view(r) for r in doc.readings]
	return out


@frappe.whitelist(methods=["POST"])
def save_check(
	doctype: str, name: str, readings: str | list | None = None, notes: str | None = None, finish: int = 0
):
	doctype = _check_doctype(doctype)
	readings = frappe.parse_json(readings) if isinstance(readings, str) else readings
	return _check_view(checks.save_readings(doctype, name, readings or [], notes, finish=bool(int(finish))))


@frappe.whitelist(methods=["POST"])
def recheck(doctype: str, name: str):
	return checks.create_recheck(_check_doctype(doctype), name).as_dict()


@frappe.whitelist(methods=["POST"])
def corrective_action(doctype: str, name: str):
	qa = checks.raise_corrective_action(_check_doctype(doctype), name)
	return {"name": qa.name}


@frappe.whitelist(methods=["POST"])
def complete_fix(quality_action: str, row_name: str, resolution: str):
	return {"status": checks.complete_resolution(quality_action, row_name, resolution).status}


@frappe.whitelist(methods=["POST"])
def stop_work(name: str, reason: str):
	_check_doctype("Safety")
	return checks.stop_work(name, reason).as_dict()


@frappe.whitelist(methods=["POST"])
def add_check(task: str, template: str):
	get_task(task)
	return checks.add_planned(task, template).as_dict()


@frappe.whitelist(methods=["POST"])
def remove_check(doctype: str, name: str):
	return checks.remove_planned(_check_doctype(doctype), name).as_dict()


@frappe.whitelist(methods=["POST"])
def assign_check(doctype: str, name: str, inspector: str, due_date: str | None = None):
	return checks.reassign(_check_doctype(doctype), name, inspector, due_date).as_dict()


@frappe.whitelist(methods=["GET"])
def inspector_options(doctype: str, name: str):
	doctype = _check_doctype(doctype)
	require_any_access(CAN_DECIDE, CAN_MANAGE_QUALITY, CAN_MANAGE_SAFETY)
	doc = frappe.get_doc(doctype, name)
	task = get_task(doc.task)
	require_access(task)
	return [{"user": u, "name": full_name(u)} for u in checks.inspector_candidates(doc, task)]


# ---------------------------------------------------------------- requests


@frappe.whitelist(methods=["POST"])
def ask_for_time(task: str, new_end_date: str, reason: str, evidence: str | None = None):
	return requests.request_extension(task, new_end_date, reason, evidence).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_extensions")
def decide_time(name: str, approve: int, notes: str | None = None, days: int | None = None):
	return requests.decide_extension(name, bool(int(approve)), notes, days).as_dict()


@frappe.whitelist(methods=["GET"])
@requires_feature("enable_extensions")
def extension_rule(task: str):
	"""The deadline extension rule on a task, for the Deadline Extension dialog (None when no rule
	applies)."""
	from anant.services import extension_rules

	doc = get_task(task)
	require_access(doc)
	return extension_rules.summary(doc)


@frappe.whitelist(methods=["GET"])
@requires_feature("enable_extensions")
def extension_impact(task: str, new_end_date: str):
	"""Preview downstream tasks and milestones that would slip if `task` moves to `new_end_date`."""
	from frappe.utils import date_diff, getdate

	from anant.services import extension_rules

	doc = get_task(task)
	require_access(doc)
	if not doc.get("exp_end_date") or not new_end_date:
		return {"affected_count": 0, "max_slip_days": 0, "milestone_count": 0, "milestones_affected": [], "tasks": []}
	extra_days = date_diff(getdate(new_end_date), getdate(doc.exp_end_date))
	return extension_rules.cascade_impact(doc.name, extra_days)


@frappe.whitelist(methods=["POST"])
def hand_over(
	task: str,
	handover_type: str,
	reason: str,
	to_user: str | None = None,
	checklist: str | list | None = None,
	from_user: str | None = None,
	instructions: str | None = None,
	files: str | list | None = None,
):
	checklist = frappe.parse_json(checklist) if isinstance(checklist, str) else checklist
	files = frappe.parse_json(files) if isinstance(files, str) else files
	if handover_type == "Leave this task":
		to_user = None  # the project manager picks who takes over when approving
	return requests.start_handover(
		task, handover_type, reason, to_user, checklist, from_user, instructions=instructions, files=files
	).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_handover")
def answer_handover(name: str, accept: int, notes: str | None = None):
	return requests.respond_handover(name, bool(int(accept)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_handover")
def decide_handover(name: str, approve: int, notes: str | None = None, to_user: str | None = None):
	return requests.decide_handover(name, bool(int(approve)), notes, to_user or None).as_dict()


@frappe.whitelist(methods=["POST"])
def ask_for_help(
	task: str, ask_user: str, reason: str, share_offered: float = 0, department: str | None = None
):
	return requests.ask_for_help(task, ask_user, reason, share_offered, department).as_dict()


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_collaboration")
def decide_help(name: str, approve: int, notes: str | None = None):
	return requests.decide_help(name, bool(int(approve)), notes).as_dict()


@frappe.whitelist(methods=["GET"])
def fix_list(quality_action: str):
	"""Open fixes on a corrective action, for the 'Mark fixed' dialog."""
	qa = frappe.get_doc("Quality Action", quality_action)
	me = frappe.session.user
	if qa.get("anant_task"):
		# the people a fix is assigned to, the task's users and check managers may see the fixes
		task = frappe.get_doc("Task", qa.anant_task)
		require_access(task)
		allowed = (
			any(r.responsible == me for r in qa.resolutions)
			or is_member(task, me)
			or has_access(CAN_DECIDE, company=task.company)
			or checks.can_manage(
				checks.kind_of(qa.get("anant_check_doctype") or "Anant Quality Inspection"), company=task.company
			)
			or qa.has_permission("read")
		)
		if not allowed:
			frappe.throw(_("Not Permitted"), frappe.PermissionError)
	else:
		qa.check_permission("read")
	return {
		"name": qa.name,
		"status": qa.status,
		"task": qa.get("anant_task"),
		"rows": [
			{"name": r.name, "problem": r.problem, "status": r.status, "responsible": r.responsible,
			 "responsible_name": full_name(r.responsible), "resolution": r.resolution}
			for r in qa.resolutions
		],
	}


@frappe.whitelist(methods=["POST"])
@requires_feature("enable_collaboration")
def answer_help(name: str, accept: int, notes: str | None = None):
	return requests.respond_help(name, bool(int(accept)), notes).as_dict()


@frappe.whitelist(methods=["POST"])
def withdraw(doctype: str, name: str):
	if doctype not in ("Anant Deadline Extension", "Anant Collaboration Request", "Anant Handover"):
		frappe.throw(_("This record cannot be withdrawn."))
	return requests.withdraw(doctype, name).as_dict()


@frappe.whitelist(methods=["GET"])
def approvals():
	"""Only items waiting on the signed-in user, so no permission check is needed here."""
	return requests.approvals_for()


# ---------------------------------------------------------------- task drawer


@frappe.whitelist(methods=["GET"])
def drawer_detail(task: str):
	"""The task drawer: the panel data plus description, comments, attachments and activity."""
	import html

	from frappe.utils import strip_html
	from frappe.utils.html_utils import sanitize_html

	out = panel(task)
	doc = frappe.get_doc("Task", task)
	out["description"] = sanitize_html(doc.description or "")
	out["comments"] = [
		{
			"name": c.name,
			"by": c.owner,
			"by_name": full_name(c.owner),
			"text": html.unescape(strip_html((c.content or "").replace("<br>", "\n"))),
			"html": sanitize_html(c.content or "", always_sanitize=True),
			"on": c.creation,
		}
		for c in frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Task", "reference_name": doc.name, "comment_type": "Comment"},
			fields=["name", "owner", "content", "creation"],
			order_by="creation desc",
			limit=20,
		)
	]
	out["attachments"] = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Task", "attached_to_name": doc.name, "is_folder": 0},
		fields=["name", "file_name", "file_url", "creation"],
		order_by="creation desc",
		limit=50,
	)
	out["can_attach"] = bool(doc.has_permission("write"))  # what the standard upload asks for
	out["activity"] = frappe.get_all(
		"Anant Activity",
		filters={"task": doc.name},
		fields=["activity_type", "user", "on", "summary"],
		order_by="creation desc",
		limit=30,
	)
	hide = checks.hide_inspector(doc)
	for a in out["activity"]:
		if hide and a.activity_type in checks.INSPECTOR_ACTIVITY:
			# blind audit: the task's people do not see who checked or stopped the work
			a.user = None
			a.user_name = _("Assigned Inspector")
		else:
			a.user_name = full_name(a.user)
	out["can_handover"] = (
		has_access(CAN_HANDOVER)
		and bool(get_settings().enable_handover)
		and not out["open_requests"]["handover"]
		and out["stage"] not in ("Done", "Cancelled")
	)
	return out


@frappe.whitelist(methods=["POST"])
@per_user_limit(60, 60)
def add_comment(task: str, content: str, rich: int = 0):
	"""A comment on the task, the same as one written on the standard form. rich: content is HTML
	from the comment editor, where @ mentions a user; Frappe notifies them when it is saved."""
	doc = get_task(task)
	require_access(doc)
	if int(rich or 0):
		html = _rich_comment(doc, content or "")
	else:
		text = (content or "").strip()
		if not text:
			frappe.throw(_("Enter a comment."))
		html = frappe.utils.escape_html(text).replace("\n", "<br>")
	comment = doc.add_comment("Comment", html, comment_email=frappe.session.user, comment_by=frappe.session.user)
	return {"name": comment.name}


def _rich_comment(doc, content: str) -> str:
	from frappe.core.doctype.file.utils import extract_images_from_html
	from frappe.desk.notifications import extract_mentions
	from frappe.utils.html_utils import sanitize_html

	if not frappe.utils.strip_html(content).strip() and "<img" not in content:
		frappe.throw(_("Enter a comment."))
	content = sanitize_html(content, always_sanitize=True)
	# the notification carries the comment, so it only goes to people who may open the task
	for user in set(extract_mentions(content)):
		if not _may_open(doc, user):
			frappe.throw(_("{0} does not have access to this task and cannot be mentioned.").format(full_name(user)))
	return extract_images_from_html(doc, content, is_private=True)


def _may_open(doc, user: str) -> bool:
	return bool(frappe.db.exists("User", user)) and bool(doc.has_permission("read", user=user))


@frappe.whitelist(methods=["GET"])
def mention_users(task: str, search_term: str = ""):
	"""Users who can be mentioned in a comment on the task: those who may open it."""
	doc = get_task(task)
	require_access(doc)
	term = (search_term or "").strip()
	if not term:
		return []
	out = []
	for row in frappe.get_all(
		"User",
		filters={
			"name": ["not in", ("Administrator", "Guest")],
			"allowed_in_mentions": 1,
			"user_type": "System User",
			"enabled": 1,
		},
		or_filters={"full_name": ["like", f"%{term}%"], "name": ["like", f"%{term}%"]},
		fields=["name as id", "full_name as value"],
		order_by="full_name asc",
		limit=50,
	):
		if _may_open(doc, row.id):
			out.append(row)
		if len(out) == 10:
			break
	return out


# ---------------------------------------------------------------- check outcomes


@frappe.whitelist(methods=["POST"])
def postpone_check(doctype: str, name: str, until: str, reason: str):
	return checks.postpone(_check_doctype(doctype), name, until, reason).as_dict()


@frappe.whitelist(methods=["POST"])
def waive_check(doctype: str, name: str, reason: str):
	return checks.waive(_check_doctype(doctype), name, reason).as_dict()


# ---------------------------------------------------------------- bulk actions (Team Board)


def _bulk(tasks, fn, key: str = CAN_DECIDE) -> dict:
	"""Run fn on each task on its own (see _each)."""
	from anant.services.access import check_delegation

	require_any_access(key)
	names = frappe.parse_json(tasks) if isinstance(tasks, str) else (tasks or [])
	if not names:
		frappe.throw(_("Select at least one task."))
	if len(names) > 200:
		frappe.throw(_("A maximum of 200 tasks can be selected at a time."))

	def run(name):
		doc = get_task(name)
		require_access(doc)
		check_delegation(doc, key)  # a delegation must cover this task's company
		fn(doc)

	return _each(names, run)


def _each(names: list, fn) -> dict:
	"""Run fn on each name on its own: one failing never undoes or stops the others."""
	out = {"succeeded": [], "failed": []}
	for name in names:
		sp = f"anant_bulk_{frappe.generate_hash(length=8)}"
		frappe.db.savepoint(sp)
		try:
			fn(name)
			out["succeeded"].append(name)
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			frappe.clear_last_message()
			if isinstance(e, (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError)):
				error = frappe.utils.strip_html(str(e)) or e.__class__.__name__
			else:
				# an unexpected error: keep the details in the Error Log, not on the screen
				frappe.log_error(title=f"Anant bulk action failed on {name}")
				error = _("An error occurred. Refer to the Error Log for details.")
			out["failed"].append({"task": name, "error": error})
		finally:
			clear_action_flags()  # nothing one task set can reach the next
	return out


@frappe.whitelist(methods=["POST"])
@per_user_limit(20, 60)
def bulk_assign_owner(tasks: str | list, owner: str):
	"""Make `owner` the Task Owner of each task (the previous owner's share moves to them)."""
	from anant.services import team as team_service
	from anant.services.access import user_can_access_project

	if not owner or not frappe.db.get_value("User", owner, "enabled"):
		frappe.throw(_("Select an active user as the Task Owner."))

	def run(doc):
		if not user_can_access_project(owner, doc.project, doc.company):
			frappe.throw(_("{0} does not have access to this project.").format(full_name(owner)))
		current = team_service.task_owner(doc)
		if current == owner:
			return
		if current:
			team_service.transfer_owner(doc, current, owner, via="Hand over")
		else:
			row = next((r for r in doc.anant_team if r.user == owner), None)
			taken = sum(float(r.share or 0) for r in doc.anant_team if r.user != owner)
			if row:
				row.member_role = team_service.OWNER
				row.share = max(100 - taken, 0) if not row.share else row.share
			else:
				doc.append(
					"anant_team",
					{"user": owner, "member_role": team_service.OWNER, "share": max(100 - taken, 0), "joined_via": "Assigned"},
				)
		doc.save(ignore_permissions=True)

	return _bulk(tasks, run, key=CAN_ASSIGN)  # the same permission the Task form asks for


@frappe.whitelist(methods=["POST"])
@per_user_limit(20, 60)
def bulk_add_check(tasks: str | list, template: str):
	return _bulk(tasks, lambda doc: checks.add_planned(doc.name, template))


@frappe.whitelist(methods=["POST"])
@per_user_limit(20, 60)
def bulk_move(tasks: str | list, stage: str | None = None, notes: str | None = None, state: str | None = None):
	"""Move each task to a workflow state (or, for older callers, an Anant stage) with a step the
	signed-in user may take. Sending back needs the reason for amendment, which is written to
	every task."""
	from anant.constants import STAGE_CHANGES, STAGE_DONE, STAGES

	if state:
		meta = next((m for m in workflows.states_meta() if m["name"] == state), None)
		if not meta:
			frappe.throw(_("Unknown state {0}.").format(state))
		if not workflows.state_field():
			# no workflow: the states are the Task statuses, each with its Anant stage
			stage = workflows.derive_stage(meta, is_start=meta["is_start"])
		rework, closed = meta["is_rework"], meta["is_closed"]
	else:
		if stage not in STAGES:
			frappe.throw(_("Unknown stage {0}.").format(stage))
		rework, closed = stage == STAGE_CHANGES, stage == STAGE_DONE
	if rework and not (notes or "").strip():
		frappe.throw(_("Reason for amendment is required."))

	def run(doc):
		open_round = reviews.open_round(doc.name)
		if open_round and (rework or closed):
			# a task under review moves through the decision, so the round closes too
			reviews.decide(open_round, "Sent back" if rework else "Approved", notes)
			return
		if rework:
			reviews.write_amendment_remarks(doc, notes)
		if state and workflows.state_field():
			step = next((t for t in workflows.transitions_for(doc) if t["next_state"] == state), None)
			if not step:
				frappe.throw(
					_("The task workflow has no transition from '{0}' to '{1}' available to you.").format(workflows.task_state(doc), state)
				)
			workflows.run_step(doc.name, step["action"])
			return
		workflows.apply_to_stage(doc, stage)

	return _bulk(tasks, run)


# ---------------------------------------------------------------- several approvals at once


@frappe.whitelist(methods=["POST"])
@per_user_limit(20, 60)
def bulk_approve(names: str | list):
	"""Approve several requests on the Approvals screen as they were asked for. Each goes through its
	own decision, with every check that has. A request that needs a closer look (approvals_for marks
	it can_bulk = 0) is left for its own dialog."""
	names = frappe.parse_json(names) if isinstance(names, str) else (names or [])
	names = list(dict.fromkeys(names))
	if not names:
		frappe.throw(_("Select at least one request."))
	if len(names) > 200:
		frappe.throw(_("A maximum of 200 requests can be selected at a time."))
	pending = {r["name"]: r for r in requests.approvals_for() if r["actionable"]}

	def run(name):
		row = pending.get(name)
		if not row:
			frappe.throw(_("This request is no longer pending your decision."))
		if not row["can_bulk"]:
			frappe.throw(_("This request must be reviewed and decided individually."))
		if row["kind"] == "extension":
			requests.decide_extension(name, True, days=row["extra_days"])
		elif row["kind"] == "help":
			requests.decide_help(name, True)
		else:
			requests.decide_handover(name, True)

	out = _each(names, run)
	for f in out["failed"]:
		f["task"] = (pending.get(f["task"]) or {}).get("task_subject") or f["task"]
	return out


# ---------------------------------------------------------------- out of office


@frappe.whitelist(methods=["POST"])
def set_delegation(to_user: str, from_date: str, to_date: str, reason: str | None = None, company: str | None = None):
	"""Name someone to act in your place (reviews, approvals, decisions) while you are away."""
	doc = frappe.get_doc(
		{
			"doctype": "Anant Delegation",
			"from_user": frappe.session.user,
			"to_user": to_user,
			"from_date": from_date,
			"to_date": to_date,
			"company": company,
			"reason": reason,
			"active": 1,
			"status": "Waiting for answer",
		}
	).insert(ignore_permissions=True)
	from anant.services import activity
	from anant.services.requests import answer_link

	# nothing is handed on until they accept (answer_delegation)
	activity.notify(
		to_user,
		_("{0} has nominated you as delegate from {1} to {2}").format(full_name(frappe.session.user), from_date, to_date),
		doc=doc,
		message=reason,
		link=answer_link(doc),
	)
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def answer_delegation(name: str, accept: int, notes: str | None = None):
	"""The person named in an Out of office accepts (and starts acting for them on its first day) or
	declines (and it ends)."""
	doc = frappe.get_doc("Anant Delegation", name)
	if doc.to_user != frappe.session.user:
		frappe.throw(_("Only {0} can respond to this request.").format(full_name(doc.to_user)), frappe.PermissionError)
	if not doc.active or doc.status != "Waiting for answer":
		frappe.throw(_("This delegation has already been responded to or has ended."))
	accept = bool(int(accept))
	if not accept and not (notes or "").strip():
		frappe.throw(_("Enter the reason for declining."))
	doc.status = "Accepted" if accept else "Declined"
	doc.answer_notes = (notes or "").strip() or None
	if not accept:
		doc.active = 0
	doc.flags.anant_answer = True
	doc.save(ignore_permissions=True)
	# saving it gave them the roles (and task shares) of the person away, from its first day
	# (AnantDelegation.on_update; a daily job starts later periods and ends finished ones)
	from anant.services import activity

	activity.notify(
		doc.from_user,
		(_("{0} accepted the delegation from {1} to {2}") if accept else _("{0} declined the delegation from {1} to {2}")).format(
			full_name(doc.to_user), doc.from_date, doc.to_date
		),
		doc=doc,
		message=doc.answer_notes,
	)
	return {"status": doc.status}


@frappe.whitelist(methods=["POST"])
def end_delegation(name: str):
	doc = frappe.get_doc("Anant Delegation", name)
	if doc.from_user != frappe.session.user and not has_access(CAN_SETUP, own_only=True):
		frappe.throw(_("Only the user who is out of office can end this delegation."), frappe.PermissionError)
	doc.active = 0
	doc.save(ignore_permissions=True)  # takes back the roles it gave (AnantDelegation.on_update)
	return {"ok": 1}


@frappe.whitelist(methods=["GET"])
def check_templates():
	"""Enabled check templates the signed-in user may add to tasks (for Team Board bulk actions)."""
	settings = get_settings()
	kinds = [
		kind
		for kind in CHECK_DOCTYPES
		if checks.can_manage(kind)
		and settings.get("enable_safety_checks" if kind == "Safety" else "enable_quality_checks")
	]
	if not kinds:
		return []
	return [frappe._dict(name=t.name, check_type=t.check_type) for t in templates.templates(kinds)]


@frappe.whitelist(methods=["GET"])
@per_user_limit(30, 60)
def check_certificate(doctype: str, name: str):
	"""The finished check's certificate as a PDF. Anant checks access (the task, or the check
	duties) itself, because the people who need the certificate (project managers, the task's
	users) often have no print permission on Anant's check doctypes."""
	from frappe.utils.print_utils import get_print

	doctype = _check_doctype(doctype)
	check = frappe.get_doc(doctype, name)
	task = frappe.get_doc("Task", check.task)
	kind = checks.kind_of(doctype)
	if not (checks.can_record(check) or has_access(CAN_DECIDE, company=task.company)):
		# everyone else needs to be able to open the task itself (its users, people it is shared with)
		task.check_permission("read")
	require_access(task)
	if check.status not in RESULT_CHECK_STATUSES:
		frappe.throw(_("The certificate is available once the inspection is completed."))
	fmt = "Anant Safety Certificate" if kind == "Safety" else "Anant Quality Certificate"
	frappe.flags.ignore_print_permissions = True
	try:
		pdf = get_print(doctype, name, fmt, as_pdf=True, no_letterhead=0)
	finally:
		frappe.flags.ignore_print_permissions = False
	frappe.local.response.filename = f"{name}.pdf"
	frappe.local.response.filecontent = pdf
	frappe.local.response.type = "pdf"
