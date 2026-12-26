"""Quality and safety checks.

How a check reaches an inspector (decided 8 Dec 2026):
1. When a task is created, Anant plans checks from the templates whose rules match it.
   The project manager can add or remove planned checks.
2. When the task enters a workflow state ticked "Checks must pass", planned checks open: the
   template's check points are copied into the check, and it is assigned (Assign To) to a
   person with the matching permission who can see the project and is not on the task team.
3. The inspector records readings or answers. Failed points can raise a Quality Action.
   A re-check is a new check linked to the failed one; when it passes the failed one is closed.
4. A safety officer can stop work. Stopped tasks cannot move in the workflow until a safety
   re-check passes. A task cannot reach Done while a check is planned, open or failed.
"""


import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, today

from anant.constants import (
	CAN_DECIDE,
	CAN_QUALITY,
	CAN_SAFETY,
	CAN_SETUP,
	CHECK_DOCTYPES,
	CLOSED_CHECK_STATUSES,
	MANAGE_CHECK,
	OPEN_CHECK_STATUSES,
	RESULT_CHECK_STATUSES,
)
from anant.services import activity, templates
from anant.services.access import (
	clears_acting_for,
	has_access,
	require_access,
	require_any_access,
	user_can_access_project,
	visible_companies,
	visible_projects,
)
from anant.services.access import (
	label as access_label,
)
from anant.services.common import deciders_for, full_name, not_on_own_task, people_with_access_on
from anant.services.settings import feature_on
from anant.services.team import share_read, task_owner, team_users

FEATURE = {"Quality": "enable_quality_checks", "Safety": "enable_safety_checks"}
INSPECT = {"Quality": CAN_QUALITY, "Safety": CAN_SAFETY}
ACTIVITY = {"Quality": "Quality inspection", "Safety": "Safety inspection"}
CLOSED = CLOSED_CHECK_STATUSES
RECORDABLE = ("Open", "Postponed")


def can_manage(kind: str, user: str | None = None, company: str | None = None) -> bool:
	"""Project managers and the quality / safety manager of this kind run checks for everyone."""
	return has_access(CAN_DECIDE, user, company=company) or has_access(MANAGE_CHECK[kind], user, company=company)



def require_manage(kind: str):
	require_any_access(CAN_DECIDE, MANAGE_CHECK[kind])


def _load(doctype: str, name: str, lock: bool = False, needs: tuple = ()):
	"""Load a check (row-locked when it is about to change) and check the user may see its task.
	With needs: someone who has them only through Out of office must be covered for this
	task's company, by someone who is not on the task."""
	if lock:
		frappe.db.get_value(doctype, name, "name", for_update=True)
	check = frappe.get_doc(doctype, name)
	task = frappe.get_doc("Task", check.task)
	require_access(task)
	if needs:
		from anant.services.access import check_delegation

		check_delegation(task, *needs)
	return check, task


def kind_of(doctype: str) -> str:
	for kind, dt in CHECK_DOCTYPES.items():
		if dt == doctype:
			return kind
	frappe.throw(_("{0} is not an Anant inspection.").format(doctype))


def enabled_kinds() -> list[str]:
	return [k for k in CHECK_DOCTYPES if feature_on(FEATURE[k])]


# ---------------------------------------------------------------- planning


def suggested_templates(task) -> list[str]:
	kinds = enabled_kinds()
	if not kinds:
		return []
	values = {"Task Type": task.get("type"), "Project": task.get("project")}
	if task.get("project"):
		values["Project Type"] = frappe.db.get_value("Project", task.project, "project_type")
	conditions = [(k, v) for k, v in values.items() if v]
	if not conditions:
		return []
	matched = set()
	for applies_to, value in conditions:
		matched.update(
			frappe.get_all(
				"Anant Inspection Template Rule",
				filters={"parenttype": templates.TEMPLATE, "applies_to": applies_to, "value": value},
				pluck="parent",
			)
		)
	if not matched:
		return []
	return [t.name for t in templates.templates(kinds, names=matched) if _qap_applies(t.name, task, values)]


def _qap_applies(template: str, task, values: dict) -> bool:
	"""A template's rules are alternatives: any one of them is enough. A template made from a Quality
	Assurance Plan is for that plan's stage AND project (or project type) AND company, so all of
	them have to match; otherwise one project's QAP would reach every project."""
	plan = frappe.db.get_value(templates.TEMPLATE, template, "anant_quality_plan")
	if not plan:
		return True
	company = frappe.db.get_value("Anant Quality Plan", plan, "company")
	if company and task.get("company") and company != task.get("company"):
		return False
	rules = frappe.get_all(
		"Anant Inspection Template Rule",
		filters={"parenttype": templates.TEMPLATE, "parent": template},
		fields=["applies_to", "value"],
	)
	return all(values.get(r.applies_to) == r.value for r in rules)


def plan_from_rules(task):
	"""after_insert: plan suggested checks."""
	created = [plan_check(task, t, quiet=True) for t in suggested_templates(task)]
	if created:
		frappe.db.set_value("Task", task.name, "anant_checks_required", 1, update_modified=False)
	return created


def plan_check(task, template: str, quiet: bool = False):
	kind = templates.kind_of_template(template)
	if not kind:
		frappe.throw(_("{0} is not an Anant inspection template.").format(template))
	if not feature_on(FEATURE[kind]):
		frappe.throw(_("{0} inspections are disabled.").format(_(kind)))
	doctype = CHECK_DOCTYPES[kind]
	if frappe.db.exists(
		doctype, {"task": task.name, "template": template, "status": ["in", ["Planned", *RECORDABLE]]}
	):
		if quiet:
			return None
		frappe.throw(_("{0} is already added to this task.").format(template))
	check = frappe.get_doc({"doctype": doctype, "task": task.name, "template": template, "status": "Planned"})
	_seed_qap_metadata(check)
	check.insert(ignore_permissions=True)
	return check


@clears_acting_for
def add_planned(task_name: str, template: str):
	"""Project manager (or the quality / safety manager) adds a check to a task."""
	kind = templates.kind_of_template(template)
	if not kind:
		frappe.throw(_("Inspection template {0} was not found.").format(template))
	from anant.services.settings import require_check_feature

	require_check_feature(kind)
	needs = (CAN_DECIDE, MANAGE_CHECK[kind], INSPECT[kind])  # only this kind's own people
	require_any_access(*needs)
	task = frappe.get_doc("Task", task_name)
	require_access(task)
	from anant.services.access import check_delegation

	check_delegation(task, *needs)  # a delegate must be covered for this task's company
	check = plan_check(task, template)
	frappe.db.set_value("Task", task.name, "anant_checks_required", 1, update_modified=False)
	if _task_in_checks_state(task):
		open_check(check)
	return check


@clears_acting_for
def remove_planned(doctype: str, name: str):
	kind = kind_of(doctype)
	require_manage(kind)
	check, _task = _load(doctype, name, lock=True, needs=(CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status != "Planned":
		frappe.throw(_("Only planned inspections can be removed. Cancel an open inspection instead."))
	check.status = "Cancelled"
	check.save(ignore_permissions=True)
	return check


def _task_in_checks_state(task) -> bool:
	"""Checks added now should open at once: the task is in a "checks must pass" state, or it is
	already up for review on a workflow (or no workflow) that has no checks step of its own."""
	from anant.constants import STAGE_IN_REVIEW
	from anant.services.workflows import get_map, state_row

	wf_map = get_map(task.get("company"))
	row = state_row(task, wf_map)
	if row and row.checks_must_pass:
		return True
	has_checks_step = bool(wf_map and any(r.checks_must_pass for r in wf_map.states))
	return task.get("anant_stage") == STAGE_IN_REVIEW and not has_checks_step


# ---------------------------------------------------------------- opening and assigning


def on_enter_checks_state(task):
	"""Called from the Task dispatcher when a state with checks_must_pass is entered."""
	for kind in enabled_kinds():
		doctype = CHECK_DOCTYPES[kind]
		for name in frappe.get_all(doctype, filters={"task": task.name, "status": "Planned"}, pluck="name"):
			open_check(frappe.get_doc(doctype, name))


def copy_points(check):
	"""The template's check points become the inspection's readings (standard Quality Inspection
	Reading rows, with the template's acceptance criteria)."""
	check.set("readings", [])
	for row in templates.reading_rows(check.template):
		check.append("readings", row)


def _seed_qap_metadata(check):
	"""Carry QAP link and Hold/Witness multi-party sign-off rows onto Quality Inspections."""
	if check.doctype != "Anant Quality Inspection" or not check.get("template"):
		return
	if not check.get("qap_reference"):
		qap_name = frappe.db.get_value(templates.TEMPLATE, check.template, "anant_quality_plan")
		if qap_name:
			check.qap_reference = qap_name
	# the inspection points are copied when it opens, so the parties are read again then, unless
	# someone has been named or has signed already
	untouched = all(
		w.status == "Pending" and not (w.user or w.representative_name or w.organization)
		for w in check.get("witnesses") or []
	)
	if untouched:
		check.set("witnesses", [])
		from anant.services import qap

		party_rows = qap.required_witness_parties(check.template)
		for w in party_rows:
			check.append("witnesses", w)
		if len(party_rows) == 1 and not check.get("inspector_party_type"):
			check.inspector_party_type = party_rows[0]["party_type"]


def open_check(check, inspector: str | None = None):
	copy_points(check)
	_seed_qap_metadata(check)
	check.status = "Open"
	check.due_date = check.due_date or today()
	check.opened_on = check.get("opened_on") or now_datetime()
	task = frappe.get_doc("Task", check.task)
	check.inspector = inspector or check.inspector or pick_inspector(check, task)
	check.save(ignore_permissions=True)
	if check.inspector:
		assign(check, check.inspector)
	else:
		activity.notify(
			deciders_for(task),
			_("No inspector is available for {0} on {1}. Assign an inspector manually.").format(
				check.template, task.subject
			),
			doc=check,
		)
	activity.log(
		task, ACTIVITY[kind_of(check.doctype)], _("{0} opened").format(check.template), reference=check
	)
	return check


def inspector_candidates(check, task) -> list[str]:
	key = INSPECT[kind_of(check.doctype)]
	from anant.services.team import involved_users

	return people_with_access_on(task, key, exclude=involved_users(task))


def pick_inspector(check, task) -> str | None:
	"""The candidate with the fewest open checks of this type."""
	candidates = inspector_candidates(check, task)
	if not candidates:
		return None
	load = {
		row.inspector: row.n
		for row in frappe.get_all(
			check.doctype,
			filters={"status": "Open", "inspector": ["in", candidates]},
			fields=["inspector", {"COUNT": "*", "as": "n"}],
			group_by="inspector",
		)
	}
	return sorted(candidates, key=lambda u: (load.get(u, 0), u))[0]


def assign(check, user: str):
	from frappe.desk.form.assign_to import _add

	share_read(check.task, user, "Inspection", check)
	if blind_audit_on(frappe.get_cached_doc("Task", check.task)):
		# blind audit: a personal ToDo writes the inspector into the check's "Assigned To" (and its
		# timeline), which the task's people can read. The inspector finds the check on the
		# Inspections screen and is told directly.
		activity.notify(
			user,
			_("{0} for {1}").format(check.template, check.task_subject or check.task),
			doc=check,
		)
		return
	if frappe.db.exists(
		"ToDo",
		{
			"reference_type": check.doctype,
			"reference_name": check.name,
			"allocated_to": user,
			"status": "Open",
		},
	):
		return
	_add(
		{
			"assign_to": [user],
			"doctype": check.doctype,
			"name": check.name,
			"description": _("{0} for {1}").format(check.template, check.task_subject or check.task),
			"date": check.due_date,
		},
		ignore_permissions=True,
	)


@clears_acting_for
def reassign(doctype: str, name: str, inspector: str, due_date: str | None = None):
	require_manage(kind_of(doctype))
	check, task = _load(doctype, name, lock=True, needs=(CAN_DECIDE, MANAGE_CHECK[kind_of(doctype)]))
	if check.status not in ("Planned", "Open", "Postponed"):
		frappe.throw(_("This inspection is already completed."))
	if inspector not in inspector_candidates(check, task):
		frappe.throw(_("{0} is not permitted to conduct this inspection.").format(full_name(inspector)))
	old = check.inspector
	check.inspector = inspector
	if due_date:
		check.due_date = due_date
	check.save(ignore_permissions=True)
	if old and old != inspector:
		from frappe.desk.form.assign_to import remove

		from anant.services.team import release

		release(check.task, "Inspection", check, user=old)

		try:
			remove(check.doctype, check.name, old, ignore_permissions=True)
		except Exception:
			frappe.log_error("Anant: could not remove old check assignment")
	if check.status == "Open":
		assign(check, inspector)
	return check


# ---------------------------------------------------------------- recording results


def evaluate(row) -> str | None:
	"""Judge one reading (see templates.evaluate)."""
	return templates.evaluate(row)


def can_record(check, user: str | None = None) -> bool:
	"""Anyone who carries out or manages this kind of check may record it (never on their own
	task; the screens only list checks on projects the person may see)."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	kind = kind_of(check.doctype)
	# a project manager plans, assigns and waives checks; the readings come from the people who
	# carry out or manage this kind of check
	return has_access(INSPECT[kind], user) or has_access(MANAGE_CHECK[kind], user)


def _can_record(check):
	if not can_record(check):
		kind = kind_of(check.doctype)
		frappe.throw(
			_("Recording this inspection requires the permission \"{0}\".").format(access_label(INSPECT[kind])), frappe.PermissionError
		)


@clears_acting_for
def save_readings(
	doctype: str, name: str, readings: list[dict], notes: str | None = None, finish: bool = False
):
	kind = kind_of(doctype)
	check, task = _load(doctype, name, lock=True, needs=(INSPECT[kind], MANAGE_CHECK[kind]))
	if check.status not in RECORDABLE:
		frappe.throw(_("Only open inspections can be recorded."))
	_can_record(check)
	if check.status == "Postponed":
		check.status = "Open"
	not_on_own_task(task, "inspect")
	from anant.services.access import user_can_access_project

	if frappe.session.user != "Administrator" and not user_can_access_project(
		frappe.session.user, task.get("project"), task.get("company")
	):
		frappe.throw(_("You do not have access to the project of this task."), frappe.PermissionError)
	if check.inspector != frappe.session.user:
		# the person who records the check is its inspector; the assignment moves to them
		old_inspector = check.inspector
		_close_assignment(check)
		check.inspector = frappe.session.user
		assign(check, check.inspector)
		if old_inspector:
			from anant.services.team import release

			release(check.task, "Inspection", check, user=old_inspector)
	by_idx = {cint(r.get("idx")): r for r in readings or []}
	for row in check.readings:
		data = by_idx.get(row.idx)
		if not data:
			continue
		for key, field in templates.ANSWER_FIELDS.items():
			if key in data:
				if key == "photo" and data.get("photo") and data.get("photo") != row.anant_photo:
					_attach_photo(check, data.get("photo"))
				row.set(field, data.get(key))
		evaluate(row)
	if notes is not None:
		check.notes = notes
	if finish:
		_finish(check, task)
	else:
		check.save(ignore_permissions=True)
	return check


def _finish(check, task):
	missing = [r.specification for r in check.readings if r.anant_required and not templates.answered(r)]
	if missing:
		frappe.throw(_("Complete all mandatory inspection points: {0}").format(", ".join(missing)))
	failed = [r for r in check.readings if r.status == "Rejected" and r.anant_required]
	from anant.services import rules

	rules.check_inspection_result(check, task)
	witnesses = check.get("witnesses") or []
	rejected_witnesses = [w for w in witnesses if cint(w.required) and w.status == "Rejected"]
	pending_witnesses = [w.party_type for w in witnesses if cint(w.required) and w.status == "Pending"]
	if not failed and not rejected_witnesses and pending_witnesses:
		frappe.throw(
			_("Sign-off is pending from: {0}. Use Record Witness Sign-Off on inspection {1}.").format(
				", ".join(_(p) for p in pending_witnesses), check.name
			),
			title=_("Witness Sign-Off Pending"),
		)
	check.status = "Failed" if (failed or rejected_witnesses) else "Passed"
	check.checked_on = now_datetime()
	check.save(ignore_permissions=True)
	kind = kind_of(check.doctype)
	_close_assignment(check)
	if check.status == "Passed" and check.recheck_of:
		_close_chain(check.doctype, check.recheck_of)
	verb = _("passed") if check.status == "Passed" else _("failed")
	activity.log(task, ACTIVITY[kind], _("{0} {1}").format(check.template, verb), reference=check)
	notify_team_and_managers(task, _("{0} inspection on {1} {2}").format(_(kind), task.subject, verb), check)


def _close_chain(doctype, name):
	"""A passing re-check closes the failed check it repeats (and any it repeated)."""
	seen = set()
	while name and name not in seen:
		seen.add(name)
		frappe.db.set_value(doctype, name, "status", "Re-inspected")
		name = frappe.db.get_value(doctype, name, "recheck_of")


def _close_assignment(check):
	for todo in frappe.get_all(
		"ToDo",
		filters={"reference_type": check.doctype, "reference_name": check.name, "status": "Open"},
		pluck="name",
	):
		frappe.db.set_value("ToDo", todo, "status", "Closed")


@clears_acting_for
def create_recheck(doctype: str, name: str):
	kind = kind_of(doctype)
	require_any_access(INSPECT[kind], CAN_DECIDE, MANAGE_CHECK[kind])
	check, _task = _load(doctype, name, lock=True, needs=(INSPECT[kind], CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status != "Failed":
		frappe.throw(_("Only a failed inspection can be re-inspected."))
	if frappe.db.exists(doctype, {"recheck_of": name, "status": ["in", ["Planned", *RECORDABLE]]}):
		frappe.throw(_("A re-inspection is already open."))
	from anant.services import rules

	rules.check_recheck(check, _task)
	new = frappe.get_doc(
		{
			"doctype": doctype,
			"task": check.task,
			"template": check.template,
			"recheck_of": name,
			"status": "Planned",
		}
	)
	new.insert(ignore_permissions=True)
	keep = check.inspector
	if keep and (
		not frappe.db.get_value("User", keep, "enabled") or keep not in inspector_candidates(new, _task)
	):
		keep = None  # left, disabled or now on the task: pick someone else
	return open_check(new, inspector=keep)


@clears_acting_for
def raise_corrective_action(doctype: str, name: str):
	"""One Quality Action per failed check, one resolution row per failed point."""
	kind = kind_of(doctype)
	require_any_access(INSPECT[kind], CAN_DECIDE, MANAGE_CHECK[kind])
	check, task = _load(doctype, name, lock=True, needs=(INSPECT[kind], CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status != "Failed":
		frappe.throw(_("Corrective actions can only be raised from failed inspections."))
	if check.quality_action:
		return frappe.get_doc("Quality Action", check.quality_action)
	responsible = task_owner(task)
	qa = frappe.new_doc("Quality Action")
	qa.corrective_preventive = "Corrective"
	qa.date = today()
	qa.status = "Open"
	qa.anant_task = task.name
	qa.anant_check_doctype = doctype
	qa.anant_check = name
	for row in check.readings:
		if row.status == "Rejected":
			qa.append(
				"resolutions",
				{
					"problem": (f"[{_(row.anant_severity)}] " if row.get("anant_severity") else "")
					+ f"{row.specification}: {row.reading_value or ''}"
					+ (f" ({row.anant_remarks})" if row.get("anant_remarks") else ""),
					"status": "Open",
					"responsible": responsible,
				},
			)
	for w in check.get("witnesses") or []:
		if cint(w.required) and w.status == "Rejected":
			qa.append(
				"resolutions",
				{
					"problem": _("Rejected by {0}: {1}").format(_(w.party_type), w.remarks or ""),
					"status": "Open",
					"responsible": responsible,
				},
			)
	qa.insert(ignore_permissions=True)
	if responsible:
		# the owner fixes it, so they can open it (Quality Action has no row for their role)
		frappe.share.add_docshare("Quality Action", qa.name, responsible, read=1, write=0, flags={"ignore_share_permission": True}, notify=0)
	frappe.db.set_value(doctype, name, "quality_action", qa.name)
	activity.log(task, ACTIVITY[kind], _("Corrective action {0} raised").format(qa.name), reference=check)
	activity.notify(responsible, _("Corrective action required: {0}").format(task.subject), doc=qa)
	return qa


def complete_resolution(quality_action: str, row_name: str, resolution: str):
	"""The person responsible for a fix marks their own row done."""
	frappe.db.get_value("Quality Action", quality_action, "name", for_update=True)
	qa = frappe.get_doc("Quality Action", quality_action)
	row = next((r for r in qa.resolutions if r.name == row_name), None)
	if not row:
		frappe.throw(_("The selected corrective measure does not belong to this corrective action."))
	if not (resolution or "").strip():
		frappe.throw(_("Enter the action taken to resolve the finding."))
	company = None
	if qa.get("anant_task"):
		task = frappe.get_doc("Task", qa.anant_task)
		require_access(task)
		company = task.get("company")
	kind = kind_of(qa.anant_check_doctype) if qa.get("anant_check_doctype") else None
	manager = has_access(CAN_DECIDE, company=company) or (kind and has_access(MANAGE_CHECK[kind], company=company))
	if row.responsible != frappe.session.user and not manager:
		frappe.throw(_("Only the responsible person can close this corrective measure."), frappe.PermissionError)
	row.resolution = resolution
	row.status = "Completed"
	if all(r.status == "Completed" for r in qa.resolutions):
		qa.status = "Completed"
	qa.save(ignore_permissions=True)
	return qa


# ---------------------------------------------------------------- stop work and gates


@clears_acting_for
def stop_work(name: str, reason: str):
	require_any_access(CAN_SAFETY, MANAGE_CHECK["Safety"])
	if not (reason or "").strip():
		frappe.throw(_("Enter the reason for stopping work."))
	check, task = _load("Anant Safety Inspection", name, lock=True, needs=(CAN_SAFETY, MANAGE_CHECK["Safety"]))
	if check.status not in (*RECORDABLE, "Failed"):
		frappe.throw(_("Stop Work can only be issued from an open or failed safety inspection."))
	not_on_own_task(task, "stop work on")
	check.stop_work = 1
	check.stop_work_reason = reason
	check.stopped_by = frappe.session.user
	check.stopped_on = now_datetime()
	check.save(ignore_permissions=True)
	activity.log(task, "Stop work", _("Stop Work Order issued: {0}").format(reason), reference=check)
	notify_team_and_managers(task, _("Stop Work Order issued on {0}").format(task.subject), check, message=reason)
	return check


@clears_acting_for
def postpone(doctype: str, name: str, until: str, reason: str):
	"""The inspector or the manager moves an open check to a later date. It still has to be done
	(or waived) before the task is done."""
	kind = kind_of(doctype)
	check, task = _load(doctype, name, lock=True, needs=(INSPECT[kind], CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status not in RECORDABLE:
		frappe.throw(_("Only an open inspection can be postponed."))
	if not (can_record(check) or can_manage(kind_of(doctype))):
		frappe.throw(_("Only the assigned inspector or a manager can postpone this inspection."), frappe.PermissionError)
	not_on_own_task(task, "postpone an inspection on")
	if not (reason or "").strip():
		frappe.throw(_("Enter the reason for postponement."))
	if not until or getdate(until) <= getdate(today()):
		frappe.throw(_("Select a future date."))
	from anant.services import rules

	rules.check_postpone(check, task, until)
	check.status = "Postponed"
	check.postponed_until = until
	check.postpone_reason = reason
	check.due_date = until
	check.save(ignore_permissions=True)
	kind = kind_of(doctype)
	activity.log(
		task, ACTIVITY[kind], _("{0} postponed to {1}: {2}").format(check.template, until, reason), reference=check
	)
	activity.notify(deciders_for(task) + [check.inspector], _("Inspection postponed: {0}").format(task.subject), doc=check, message=reason)
	return check


@clears_acting_for
def waive(doctype: str, name: str, reason: str):
	"""A project manager or the quality / safety manager decides a check is not needed. Never on
	their own task. A waived check no longer stops the task from being done."""
	kind = kind_of(doctype)
	require_manage(kind)
	check, task = _load(doctype, name, lock=True, needs=(CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status in CLOSED:
		frappe.throw(_("This inspection is already closed."))
	if cint(check.get("stop_work")):
		frappe.throw(
			_("This inspection has a Stop Work Order in force and cannot be waived. A safety re-inspection must be passed."),
			title=_("Work Stopped"),
		)
	not_on_own_task(task, "waive an inspection on")
	if not (reason or "").strip():
		frappe.throw(_("Enter the reason for the waiver."))
	from anant.services import rules

	rules.check_waive(check, task)
	check.status = "Waived"
	check.waived_by = frappe.session.user
	check.waived_on = now_datetime()
	check.waiver_reason = reason
	check.save(ignore_permissions=True)
	_close_assignment(check)
	activity.log(task, ACTIVITY[kind], _("{0} waived: {1}").format(check.template, reason), reference=check)
	activity.notify(
		team_users(task) + deciders_for(task) + [check.inspector],
		_("{0} inspection on {1} waived").format(_(kind), task.subject),
		doc=check,
		message=reason,
	)
	return check


def hide_inspector(task, user: str | None = None) -> bool:
	"""Blind audit: the task's users do not see who checks their work, when the company says so."""
	user = user or frappe.session.user
	if not blind_audit_on(task):
		return False
	if user == "Administrator":
		return False
	company = task.get("company")
	return not (
		has_access(CAN_DECIDE, user, company=company)
		or has_access(MANAGE_CHECK["Quality"], user, company=company)
		or has_access(MANAGE_CHECK["Safety"], user, company=company)
		or has_access(CAN_SETUP, user, own_only=True)
	)


def blind_audit_on(task) -> bool:
	"""The company keeps inspectors hidden from the task's own people."""
	from anant.services.settings import company_settings

	cs = company_settings(task.get("company"))
	return bool(cs and cs.get("hide_inspector_from_team"))


def notify_team_and_managers(task, subject: str, doc, message: str | None = None, extra=()):
	"""Tell the task's users and its project managers about a check. Under blind audit the task's
	users get the notification from Administrator, so the bell does not show who checked."""
	team = team_users(task)
	managers = [u for u in deciders_for(task) + list(extra or ()) if u and u not in team]
	if blind_audit_on(task):
		activity.notify(team, subject, doc=doc, message=message, from_user="Administrator")
		activity.notify(managers, subject, doc=doc, message=message)
	else:
		activity.notify(team + managers, subject, doc=doc, message=message)


# Activity lines that name the inspector (or the safety officer who stopped work).
INSPECTOR_ACTIVITY = ("Quality inspection", "Safety inspection", "Stop work")


def anant_inspector_name(check) -> str:
	"""For the certificates: who checked, unless the reader is on the task and the company keeps
	inspectors hidden from the team."""
	if not check or not check.get("inspector"):
		return ""
	task = frappe.get_cached_doc("Task", check.task) if check.get("task") else None
	if task is not None and hide_inspector(task):
		return _("Assigned Inspector")
	return frappe.db.get_value("User", check.inspector, "full_name") or check.inspector


def _attach_photo(check, url: str):
	"""A photo uploaded from the check dialog (private, attached to nothing yet) is attached to the
	check, so whoever may read the check may see it. The same file can have several File rows
	(Frappe keeps one per upload), so the person's own unattached row is the one used."""
	if not url:
		return
	if not url.startswith(("/files/", "/private/files/")):
		frappe.throw(_("Only uploaded files can be attached as inspection photos."), frappe.ValidationError)
	if frappe.db.exists("File", {"file_url": url, "attached_to_doctype": check.doctype, "attached_to_name": check.name}):
		return
	name = frappe.db.get_value(
		"File",
		{"file_url": url, "owner": frappe.session.user, "attached_to_name": ["is", "not set"], "is_folder": 0},
		"name",
	)
	if not name:
		frappe.throw(_("The photo was not found or belongs to another record. Upload it again."))
	frappe.db.set_value(
		"File", name, {"attached_to_doctype": check.doctype, "attached_to_name": check.name, "attached_to_field": "readings"}
	)


def stopping_check(task_name: str) -> str | None:
	"""Name of the safety check that stops work on this task, if any."""
	if not task_name:
		return None
	return frappe.db.get_value(
		"Anant Safety Inspection",
		{"task": task_name, "stop_work": 1, "status": ["not in", list(CLOSED)]},
		"name",
	)


def blocking_checks(task_name: str) -> list[str]:
	"""Checks (or a reason) that stop the task from being done."""
	out = []
	for doctype in CHECK_DOCTYPES.values():
		out += frappe.get_all(
			doctype, filters={"task": task_name, "status": ["in", list(OPEN_CHECK_STATUSES)]}, pluck="name"
		)
	if out or not enabled_kinds():
		return out
	if cint(frappe.db.get_value("Task", task_name, "anant_checks_required")):
		passed = sum(
			frappe.db.count(
				CHECK_DOCTYPES[kind], {"task": task_name, "status": ["in", ["Passed", "Re-inspected", "Waived"]]}
			)
			for kind in enabled_kinds()
		)
		if not passed:
			out.append(_("at least one passed (or waived) quality or safety inspection (none on this task yet)"))
	return out


def on_check_validate(doc, method=None):
	"""doc_events validate for both check doctypes."""
	if doc.inspector and doc.task:
		from anant.services.team import former_members

		team = frappe.get_all(
			"Anant Task Member", filters={"parenttype": "Task", "parent": doc.task}, pluck="user"
		)
		if doc.inspector in team:
			frappe.throw(
				_("{0} is assigned to this task and cannot inspect it.").format(full_name(doc.inspector))
			)
		if doc.inspector in former_members(doc.task):
			frappe.throw(
				_("{0} was previously assigned to this task and cannot inspect it.").format(full_name(doc.inspector))
			)
	if doc.template:
		tpl_kind = templates.kind_of_template(doc.template)
		if tpl_kind != kind_of(doc.doctype):
			frappe.throw(_("Template {0} is a {1} template.").format(doc.template, _(tpl_kind)))
	if doc.task and not doc.is_new() and blind_audit_on(frappe.get_cached_doc("Task", doc.task)):
		# blind audit: "last changed by" would name the inspector to anyone who can read the check
		doc.modified_by = "Administrator"
		for row in doc.get("readings") or []:
			row.modified_by = "Administrator"


def on_check_update(doc, method=None):
	"""doc_events on_update for both check doctypes: a closed inspection takes back the task share
	it gave the inspector (audit F-07). A failed one keeps it: the inspector still follows it up
	(re-inspection, corrective action, stop work) until a re-inspection closes it."""
	if doc.task and doc.status in CLOSED_CHECK_STATUSES:
		from anant.services.team import release

		release(doc.task, "Inspection", doc)


def inspector_list(
	kind: str, user: str | None = None, include_all: bool = False, include_planned: bool = False
) -> dict:
	"""Data for the Quality checks / Safety checks screens.

	The caller has already checked the user's Anant permission, so rows are read without the
	record's read permission (Anant permissions may come from a role that cannot read the record) and then
	limited to the projects and companies the user may see."""
	user = user or frappe.session.user
	doctype = CHECK_DOCTYPES[kind]
	filters = {"status": ["in", list(RECORDABLE)]}
	if not include_all:
		filters["inspector"] = user
	fields = [
		"name",
		"task",
		"task_subject",
		"project",
		"template",
		"status",
		"inspector",
		"due_date",
		"recheck_of",
		"company",
		"opened_on",
		"creation",
		"postponed_until",
	]
	if kind == "Safety":
		fields += ["stop_work"]
	open_checks = _visible_rows(user, doctype, filters=filters, fields=fields, order_by="creation desc", limit=200)
	own = set(
		frappe.get_all(
			"Anant Task Member",
			filters={"parenttype": "Task", "parent": ["in", [r.task for r in open_checks] or [""]], "user": user},
			pluck="parent",
		)
	)
	allowed = can_record(frappe._dict(doctype=doctype), user)
	for row in open_checks:
		row.on_own_task = row.task in own and user != "Administrator"
		row.can_record = allowed and not row.on_own_task
	recent = _visible_rows(user,
		doctype,
		filters={
			"status": ["in", list(RESULT_CHECK_STATUSES)],
			**({} if include_all else {"inspector": user}),
		},
		fields=fields + ["checked_on", "quality_action"],
		order_by="modified desc",
		limit=20,
	)
	actions = _visible_rows(user,
		"Quality Action",
		filters={"anant_check_doctype": doctype, "status": "Open"},
		fields=["name", "anant_task", "anant_check", "date"],
		order_by="creation desc",
		limit=50,
	)
	stopped = []
	if kind == "Safety":
		stopped = _visible_rows(user,
			doctype,
			filters={"stop_work": 1, "status": ["not in", list(CLOSED)]},
			fields=["name", "task", "task_subject", "template", "status", "quality_action", "stop_work_reason", "stopped_by", "stopped_on"],
			limit=50,
		)
	# who is on which task, and which failed checks already have a re-check, for the follow-up
	# buttons on stopped and recent rows
	followed = stopped + [r for r in recent if r.status == "Failed"]
	own |= set(
		frappe.get_all(
			"Anant Task Member",
			filters={"parenttype": "Task", "parent": ["in", [r.task for r in stopped + recent] or [""]], "user": user},
			pluck="parent",
		)
	)
	open_rechecks = set(
		frappe.get_all(
			doctype,
			filters={"recheck_of": ["in", [r.name for r in followed] or [""]], "status": ["in", ["Planned", *RECORDABLE]]},
			pluck="recheck_of",
		)
	)
	for r in stopped + recent:
		r.on_own_task = r.task in own and user != "Administrator"
		r.recheck_open = 1 if r.name in open_rechecks else 0
	for row in open_checks:
		row.overdue = bool(row.due_date and str(row.due_date) < today())
		row.due_today = str(row.due_date) == today()
	planned = (
		_visible_rows(user,
			doctype,
			filters={"status": "Planned"},
			fields=["name", "task", "task_subject", "project", "template", "inspector"],
			order_by="creation desc",
			limit=200,
		)
		if include_planned
		else []
	)
	return {"open": open_checks, "recent": recent, "actions": actions, "stopped": stopped, "planned": planned}


def _visible_rows(user: str, doctype: str, **kwargs) -> list:
	"""frappe.get_all, keeping only rows whose task the user may see (User Permissions on
	Project and Company)."""
	task_field = "anant_task" if doctype == "Quality Action" else "task"
	fields = list(kwargs.pop("fields"))
	extra = task_field not in fields
	if extra:
		fields.append(task_field)
	limit = kwargs.pop("limit", None)
	limited_user = visible_companies(user) is not None or visible_projects(user) is not None
	# a limited user's rows are filtered first and cut after, so rows they may see are never
	# pushed out by rows they may not (audit F-17)
	rows = frappe.get_all(doctype, fields=fields, limit=0 if limited_user else limit, **kwargs)
	if limited_user:
		tasks = {r.get(task_field) for r in rows if r.get(task_field)}
		where = {
			t.name: (t.project, t.company)
			for t in frappe.get_all(
				"Task", filters={"name": ["in", list(tasks) or [""]]}, fields=["name", "project", "company"]
			)
		}
		rows = [
			r for r in rows if user_can_access_project(user, *where.get(r.get(task_field), (None, None)))
		]
		if limit:
			rows = rows[:limit]
	if extra:
		for r in rows:
			r.pop(task_field, None)
	return rows


@clears_acting_for
def open_planned(doctype: str, name: str):
	"""A manager opens a planned check now, without waiting for the task's check step."""
	kind = kind_of(doctype)
	require_manage(kind)
	check, _task = _load(doctype, name, lock=True, needs=(CAN_DECIDE, MANAGE_CHECK[kind]))
	if check.status != "Planned":
		frappe.throw(_("Only a planned inspection can be opened."))
	return open_check(check)


@clears_acting_for
def sign_off_witness(
	name: str,
	party_type: str,
	decision: str,
	remarks: str | None = None,
	row_name: str | None = None,
	representative_name: str | None = None,
):
	"""Record a party's (Own Team, Customer, TPI or Vendor) sign-off on a Quality Inspection: by the
	person named on the row, or by a quality inspector or manager on the party's behalf, with the
	name of its representative."""
	if decision not in ("Approved", "Rejected"):
		frappe.throw(_("Witness decision must be Approved or Rejected."))
	if decision == "Rejected" and not (remarks or "").strip():
		frappe.throw(_("Enter the reason for rejection."))
	doctype = "Anant Quality Inspection"
	frappe.db.get_value(doctype, name, "name", for_update=True)
	check = frappe.get_doc(doctype, name)
	task = frappe.get_doc("Task", check.task)
	if check.status not in RECORDABLE:
		frappe.throw(_("Witness sign-offs can only be recorded on open inspections."))
	user = frappe.session.user
	pending = [
		w
		for w in check.get("witnesses") or []
		if w.status == "Pending" and w.party_type == party_type and (not row_name or w.name == row_name)
	]
	target = next((w for w in pending if w.user == user), None) or (pending[0] if pending else None)
	if not target:
		frappe.throw(_("No pending sign-off was found for {0}.").format(_(party_type)))
	# separation of duties: the task's own people do not sign off its inspection
	not_on_own_task(task, "inspect", frappe.PermissionError)
	if target.user != user and user != "Administrator":
		needs = (INSPECT["Quality"], MANAGE_CHECK["Quality"], CAN_DECIDE)
		if not any(has_access(key, user, company=task.get("company")) for key in needs):
			frappe.throw(
				_("You are not permitted to sign off as {0} on this inspection.").format(_(party_type)),
				frappe.PermissionError,
			)
		_load(doctype, name, needs=needs)  # the task's project, and any Out of Office cover

	target.status = decision
	target.signed_by = user
	target.signed_on = now_datetime()
	if remarks is not None:
		target.remarks = remarks
	if representative_name:
		target.representative_name = representative_name
	check.save(ignore_permissions=True)
	activity.log(
		task,
		ACTIVITY["Quality"],
		_("{0} sign-off on {1}: {2}").format(_(target.party_type), check.template, _(decision)),
		reference=check,
	)
	return check
