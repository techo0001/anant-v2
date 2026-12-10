"""Loading ERPNext Task workflows into Anant.

Users build workflows in ERPNext's own Workflow builder. Anant reads them, suggests an Anant stage
for every state, and stores the mapping in an Anant Workflow Map. Anant never edits the workflow's
states or transitions; it only switches a workflow on when the administrator confirms.
"""

import hashlib
import json
import re

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from anant.constants import (
	STAGE_CANCELLED,
	STAGE_CHANGES,
	STAGE_DONE,
	STAGE_IN_PROGRESS,
	STAGE_IN_REVIEW,
	STAGE_NOT_STARTED,
	STAGE_TASK_STATUS,
	STAGES,
	TASK_STATUS_STAGE,
)

# ---------------------------------------------------------------- reading a map


def active_workflow() -> str | None:
	from frappe.model.workflow import get_workflow_name

	return get_workflow_name("Task") or None


def state_field() -> str | None:
	"""The Task field the active workflow keeps its state in, if that field exists.

	ERPNext lets each workflow name its own state field, and a site with no active workflow
	may have no state column on Task at all, so never assume "workflow_state".
	"""
	workflow = active_workflow()
	if not workflow:
		return None
	field = frappe.get_cached_value("Workflow", workflow, "workflow_state_field") or "workflow_state"
	if not frappe.get_meta("Task").has_field(field) or not frappe.db.has_column("Task", field):
		return None
	return field


def task_state(task) -> str | None:
	"""The task's current workflow state, or None when no workflow is active."""
	if not task:
		return None
	field = state_field()
	return task.get(field) if field else None


def adopt_workflow() -> dict:
	"""Make Anant work with the site's own Task workflow with no manual setup (runs on install and
	migrate).

	- If the active workflow has steps whose conditions cannot run on this site (for example rules
	  that read Anant v1 records), make a working copy without them and use the copy instead. The
	  original is kept, inactive, so nothing is lost.
	- If the workflow in use has no Anant map yet, map its states with the suggested stages.
	Maps an administrator already made are left alone.
	"""
	active = active_workflow()
	if not active:
		return {"workflow": None}
	target = active
	copied = False
	if broken_conditions(frappe.get_doc("Workflow", active)):
		earlier = f"{active} (working copy)"
		if frappe.db.exists("Workflow", earlier) and not broken_conditions(frappe.get_doc("Workflow", earlier)):
			target = earlier
		else:
			target = working_copy(active)
			copied = True
	elif frappe.db.exists(
		"Anant Workflow Map", {"workflow": active, "status": ["in", ["Active", "Needs review"]]}
	):
		return {"workflow": active}
	name = frappe.db.get_value("Anant Workflow Map", {"workflow": target, "company": ["is", "not set"]}, "name")
	rows = (
		[r.as_dict() for r in frappe.get_doc("Anant Workflow Map", name).states]
		if name
		else suggested_rows(target)
	)
	_map, problems = save_map(target, rows, None, activate=True)
	if problems:
		frappe.log_error(
			title="Anant could not start using a workflow on its own",
			message=f"{target}:\n" + "\n".join(problems),
		)
	return {"workflow": target, "replaced": active if target != active else None, "copied": copied, "problems": problems}


def get_map(company: str | None, workflow: str | None = None):
	"""The Active (or Needs review) map for this workflow and company, else the all-companies map."""
	workflow = workflow or active_workflow()
	if not workflow:
		return None
	for comp in ([company] if company else []) + [None]:
		name = frappe.db.get_value(
			"Anant Workflow Map",
			{
				"workflow": workflow,
				"company": comp or ["is", "not set"],
				"status": ["in", ["Active", "Needs review"]],
			},
			"name",
		)
		if name:
			return frappe.get_cached_doc("Anant Workflow Map", name)
	return None


def state_row(task, wf_map=None):
	"""The map row for the task's current workflow state, or None."""
	wf_map = wf_map if wf_map is not None else get_map(task.get("company"))
	state = task_state(task)
	if not wf_map or not state:
		return None
	for row in wf_map.states:
		if row.workflow_state == state:
			return row
	return None


def stage_for(task, wf_map=None) -> str:
	row = state_row(task, wf_map)
	if row:
		return row.stage
	if task_state(task) and (wf_map or get_map(task.get("company"))):
		# a state added to the workflow after it was mapped
		return STAGE_IN_PROGRESS
	stage = TASK_STATUS_STAGE.get(task.get("status") or "Open", STAGE_NOT_STARTED)
	if stage == STAGE_IN_PROGRESS and task.get("anant_stage") == STAGE_CHANGES:
		# ERPNext has no "changes needed" status: keep it while the task is still being worked on
		return STAGE_CHANGES
	return stage


def apply_requested_stage(doc, before, stage: str):
	"""Someone set the Stage field directly (the Kanban board does this when a card is dragged).

	Turn it into a real move: with no workflow, set the matching Task status; with a workflow,
	use a transition this user is allowed to take to a state mapped to that stage.
	"""
	if stage not in STAGES:
		frappe.throw(_("Unknown stage {0}.").format(stage))
	field = state_field()
	if not field:
		doc.status = STAGE_TASK_STATUS[stage]
		return
	for t in transitions_for(before):
		if t["stage"] == stage:
			doc.set(field, t["next_state"])
			_apply_state_update(doc, t["next_state"])
			return
	frappe.throw(
		_("The task workflow has no step from '{0}' to '{1}' that you can use.").format(
			task_state(before), _(stage)
		),
		title=_("Cannot move task"),
	)


def state_update_values(state) -> dict:
	from frappe.model.workflow import get_workflow

	return {r.update_field: r.update_value for r in get_workflow("Task").states if r.state == state and r.update_field}


def _apply_state_update(doc, state):
	from frappe.model.workflow import get_workflow

	for row in get_workflow("Task").states:
		if row.state == state and row.update_field:
			doc.set(row.update_field, row.update_value)


# ---------------------------------------------------------------- building a map

_PATTERNS = [
	(STAGE_CANCELLED, r"cancel|abandon|drop|void"),
	(STAGE_CHANGES, r"change|amend|rework|reject|return|sent back|revis|fix"),
	(STAGE_DONE, r"done|complete|approved|closed|finish|accept"),
	(STAGE_IN_REVIEW, r"review|submit|pending|inspect|check|verif|qc|await"),
	(STAGE_IN_PROGRESS, r"progress|working|start|ongoing|active|doing"),
	(STAGE_NOT_STARTED, r"open|draft|new|assign|not started|to do|todo|backlog|planned|template"),
]


def suggest_stage(state_name: str, doc_status: str | int | None = None) -> str:
	name = (state_name or "").lower()
	if str(doc_status) == "2":
		return STAGE_CANCELLED
	for stage, pattern in _PATTERNS:
		if re.search(pattern, name):
			return stage
	return STAGE_IN_PROGRESS


def fingerprint(workflow) -> str:
	if isinstance(workflow, str):
		workflow = frappe.get_doc("Workflow", workflow)
	data = {
		"states": sorted(s.state for s in workflow.states),
		"transitions": sorted(
			f"{t.state}|{t.action}|{t.next_state}|{t.allowed}|{t.condition or ''}"
			for t in workflow.transitions
		),
	}
	return hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()


def task_workflows() -> list[dict]:
	return frappe.get_all(
		"Workflow",
		filters={"document_type": "Task"},
		fields=["name", "is_active", "modified"],
		order_by="is_active desc, modified desc",
	)


def suggested_rows(workflow: str) -> list[dict]:
	wf = frappe.get_doc("Workflow", workflow)
	rows = []
	for s in wf.states:
		stage = suggest_stage(s.state, s.doc_status)
		is_check = bool(re.search(r"check|inspect|qc|safety", s.state.lower())) and stage == STAGE_IN_REVIEW
		rows.append(
			{
				"workflow_state": s.state,
				"stage": stage,
				"start_timer": 1 if stage == STAGE_IN_PROGRESS else 0,
				"open_review": 1 if stage == STAGE_IN_REVIEW and not is_check else 0,
				"checks_must_pass": 1 if is_check else 0,
				"notify_manager": 1 if stage in (STAGE_IN_REVIEW, STAGE_DONE) else 0,
			}
		)
	# a "done" state with a step on to another done state (Approved -> Completed) is a hop before
	# the end: as Done it would hide that last step, so suggest In progress (gated by the review
	# before it, so the owner may close it)
	stage_of = {r["workflow_state"]: r["stage"] for r in rows}
	for r in rows:
		if r["stage"] == STAGE_DONE and any(
			t.state == r["workflow_state"] and t.next_state != t.state and stage_of.get(t.next_state) == STAGE_DONE
			for t in wf.transitions
		):
			r.update(stage=STAGE_IN_PROGRESS, start_timer=0, notify_manager=1)
	return rows


def suggested_rows_with_levels(workflow: str) -> list[dict]:
	"""Suggested rows with the review levels numbered (for setup screens)."""
	from anant.services import levels

	return levels.detect(workflow, suggested_rows(workflow))


def gated_states(wf, wf_map) -> set[str]:
	"""States a task can only be in after passing a review or check: the review and check states
	themselves, and states reached only from them (for example "Approved" between "Team Lead
	review" and "Completed"). Done states count as passed. A changes-needed state is never
	gated: work sent back has to be reviewed again."""
	rows = {r.workflow_state: r for r in wf_map.states}
	gated = {s for s, r in rows.items() if r.open_review or r.checks_must_pass}
	if not gated:
		return set()
	passed = {s for s, r in rows.items() if r.stage == STAGE_DONE}
	start = wf.states[0].state if wf.states else None
	incoming: dict[str, set] = {}
	for t in wf.transitions:
		incoming.setdefault(t.next_state, set()).add(t.state)
	changed = True
	while changed:
		changed = False
		for state, row in rows.items():
			if state in gated or state == start or row.stage in (STAGE_CHANGES, STAGE_DONE, STAGE_CANCELLED):
				continue
			sources = incoming.get(state, set())
			if sources and sources <= gated | passed:
				gated.add(state)
				changed = True
	return gated


def check_map_warnings(wf_map) -> list[str]:
	"""Things that do not stop a map from working but often surprise people, in plain words."""
	warnings = []
	if not wf_map or not wf_map.get("workflow"):
		return warnings
	wf = frappe.get_cached_doc("Workflow", wf_map.workflow)
	stage_of = {r.workflow_state: r.stage for r in wf_map.states}
	for t in wf.transitions:
		if stage_of.get(t.state) in (STAGE_NOT_STARTED, STAGE_IN_PROGRESS, STAGE_CHANGES) and not cint(
			t.allow_self_approval
		):
			warnings.append(
				_(
					"Step '{0}' from '{1}' does not allow self approval, so people cannot take it on tasks "
					"they created themselves. Tick 'Allow Self Approval' on it in the workflow if they should."
				).format(t.action, t.state)
			)
	return warnings


def check_map(wf_map) -> list[str]:
	"""Problems with a map, in plain words. An empty list means it can be used."""
	problems = []
	wf = frappe.get_doc("Workflow", wf_map.workflow)
	if wf.document_type != "Task":
		return [_("Workflow {0} is not for Tasks.").format(wf.name)]
	mapped = {r.workflow_state: r for r in wf_map.states}
	for s in wf.states:
		if s.state not in mapped:
			problems.append(_("State '{0}' has no Anant stage.").format(s.state))
	for state in mapped:
		if state not in {s.state for s in wf.states}:
			problems.append(_("State '{0}' is no longer in the workflow.").format(state))
	for r in wf_map.states:
		if r.stage not in STAGES:
			problems.append(_("State '{0}' has an unknown stage.").format(r.workflow_state))
	done_states = {r.workflow_state for r in wf_map.states if r.stage == STAGE_DONE}
	if not done_states:
		problems.append(_("No state is mapped to Done, so tasks could never finish."))
	gated = gated_states(wf, wf_map)
	if gated:
		for t in wf.transitions:
			if t.next_state in done_states and t.state not in gated | done_states:
				problems.append(
					_("'{0}' can go straight to '{1}' without passing a review or check.").format(
						t.state, t.next_state
					)
				)
	problems.extend(broken_conditions(wf))
	return problems


# ---------------------------------------------------------------- broken transition conditions

_DOCTYPE_IN_CONDITION = re.compile(
	r"frappe\.(?:db\.)?(?:get_value|get_all|get_list|exists|count|get_doc|get_cached_value)\(\s*['\"]([^'\"]+)['\"]"
)
_DOC_FIELD = re.compile(r"\bdoc\.([a-z_][a-z0-9_]*)")


def condition_problem(condition: str | None) -> str | None:
	"""Why a transition condition cannot run on this site (a doctype or Task field it reads is
	missing), or None. ERPNext evaluates every condition of the current state on each save, so
	one broken condition breaks saving tasks in that state."""
	if not condition:
		return None
	for doctype in _DOCTYPE_IN_CONDITION.findall(condition):
		if not frappe.db.exists("DocType", doctype) or not frappe.db.table_exists(doctype):
			return _("it reads '{0}', which is not on this site").format(doctype)

	meta = frappe.get_meta("Task")
	standard = {"name", "doctype", "owner", "creation", "modified", "docstatus", "idx", "modified_by"}
	for field in _DOC_FIELD.findall(condition):
		if (
			field not in standard
			and not meta.has_field(field)
			and not hasattr(frappe.model.document.Document, field)
		):
			return _("it reads the Task field '{0}', which is not on this site").format(field)
	return None


def broken_conditions(wf) -> list[str]:
	out = []
	for t in wf.transitions:
		why = condition_problem(t.condition)
		if why:
			out.append(
				_("The step '{0}' from '{1}' to '{2}' cannot run: {3}. Use 'Make a working copy'.").format(
					t.action, t.state, t.next_state, why
				)
			)
	return out


def working_copy(workflow: str) -> str:
	"""Copy a Task workflow without the steps whose conditions cannot run here (for example
	conditions that read Anant v1 records). The copy is inactive; the original is not changed.

	- A broken condition that starts with "not" guards the normal path: keep the step, drop the
	  condition.
	- Any other broken condition guards a step that needs the missing records: drop the step.
	- A state that loses every way out keeps its old steps out (without conditions) for tasks
	  already in it, and no step leads into it any more. Every state is kept, so no task is left
	  in a state the copy does not know.
	- Anant v1 review conditions are rewritten for review levels (see translate_v1_condition).
	"""
	src = frappe.get_doc("Workflow", workflow)
	if src.document_type != "Task":
		frappe.throw(_("Workflow {0} is not for Tasks.").format(workflow))
	unique = copied_transitions(src)
	name = f"{workflow} (working copy)"
	n = 2
	while frappe.db.exists("Workflow", name):
		name = f"{workflow} (working copy {n})"
		n += 1
	keep = (
		"doctype",
		"name",
		"parent",
		"parentfield",
		"parenttype",
		"idx",
		"creation",
		"modified",
		"owner",
		"modified_by",
	)
	copy = frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": name,
			"document_type": "Task",
			"is_active": 0,
			"override_status": src.override_status,
			"send_email_alert": 0,
			"workflow_state_field": src.workflow_state_field,
			"states": [{k: v for k, v in s.as_dict().items() if k not in keep} for s in src.states],
			"transitions": [{k: v for k, v in t.items() if k not in keep} for t in unique],
		}
	)
	copy.insert(ignore_permissions=True)
	return copy.name


# Anant v1 kept its two-level review (project engineer, then project manager) in its own records
# and read them in workflow conditions. Anant v2 keeps the levels itself, so those conditions are
# rewritten: the state already says which level the task is at, and doc.anant_review_via says
# whether the open round came through an earlier level.
_DROP = object()
_V1_ROUND = "Anant Task Review Round"
_V1_ROUTE = "custom_anant_pe_review_enabled"


def translate_v1_condition(condition: str | None):
	"""The v2 form of a v1 review condition: a new condition (None for none), _DROP to leave the
	step out, or the condition unchanged when it is not a v1 review condition."""
	cond = (condition or "").strip()
	if not cond:
		return condition
	negated = cond.lower().startswith("not")
	if _V1_ROUND in cond:
		if "Pending PM Decision" in cond:
			return "not doc.anant_review_via" if negated else "doc.anant_review_via"
		if "Pending PE Review" in cond or "Pending PE Dispatch" in cond:
			return None
		return condition
	if _V1_ROUTE in cond:
		# routing into the engineer review: always go to the first level; projects that want the
		# final approver only tick "Final approver only" on the Project
		return _DROP if negated else None
	return condition


def copied_transitions(src) -> list[dict]:
	"""The steps a working copy of `src` gets (see working_copy)."""
	transitions = []
	has_v1 = any(_V1_ROUND in (t.condition or "") for t in src.transitions)
	for t in src.transitions:
		row = t.as_dict()
		if has_v1:
			new = translate_v1_condition(t.condition)
			if new is _DROP:
				continue
			if new != t.condition:
				row["condition"] = new
				transitions.append(row)
				continue
		if condition_problem(t.condition):
			if t.condition.strip().lower().startswith("not"):
				row["condition"] = None
			else:
				continue
		transitions.append(row)
	# States that only the dropped steps led out of: tasks already there keep a way out (the old
	# steps without their conditions), but no step leads into them any more.
	had_exit = {t.state for t in src.transitions}
	dead = had_exit - {t["state"] for t in transitions}
	transitions = [t for t in transitions if t["next_state"] not in dead]
	for t in src.transitions:
		if t.state in dead and t.next_state not in dead:
			row = t.as_dict()
			row["condition"] = None
			transitions.append(row)
	seen = set()
	unique = []
	for t in transitions:
		key = (t["state"], t["action"], t["allowed"], t.get("condition") or "")
		if key not in seen:
			seen.add(key)
			unique.append(t)
	return unique


def repair_v1_copy() -> str | None:
	"""If the task workflow in use is a working copy made before Anant kept review levels, and its
	original has v1 review conditions, make a new working copy that keeps the review levels, carry
	the stage map over and use it. Returns the new workflow's name, or None when nothing changed."""
	active = active_workflow()
	if not active or not active.endswith(")") or " (working copy" not in active:
		return None
	original = active.rsplit(" (working copy", 1)[0]
	if not frappe.db.exists("Workflow", original):
		return None
	src = frappe.get_doc("Workflow", original)
	if not any(_V1_ROUND in (t.condition or "") for t in src.transitions):
		return None
	sig = lambda rows: sorted(  # noqa: E731
		f"{t['state']}|{t['action']}|{t['next_state']}|{t['allowed']}|{t.get('condition') or ''}" for t in rows
	)
	current = [t.as_dict() for t in frappe.get_doc("Workflow", active).transitions]
	if sig(current) == sig(copied_transitions(src)):
		return None
	new = working_copy(original)
	maps = frappe.get_all("Anant Workflow Map", filters={"workflow": active}, fields=["name", "company", "status"])
	for m in maps:
		rows = [r.as_dict() for r in frappe.get_doc("Anant Workflow Map", m.name).states]
		for r in rows:
			r["review_level"] = 0  # number the levels again for the copy
		save_map(new, rows, m.company, activate=m.status == "Active" and not m.company)
	if not maps:
		save_map(new, suggested_rows(new), None, activate=True)
	set_workflow_active(new)
	return new


def save_map(
	workflow: str,
	rows: list[dict],
	company: str | None = None,
	activate: bool = False,
	changes_actions: str | None = None,
):
	"""Create or update the map for (workflow, company). Returns (map, problems)."""
	name = frappe.db.get_value(
		"Anant Workflow Map", {"workflow": workflow, "company": company or ["is", "not set"]}, "name"
	)
	wf_map = frappe.get_doc("Anant Workflow Map", name) if name else frappe.new_doc("Anant Workflow Map")
	wf_map.workflow = workflow
	wf_map.company = company
	if changes_actions is not None:
		wf_map.changes_actions = changes_actions
		frappe.local.anant_changes_actions = None
	wf_map.flags.all_companies = not company
	wf_map.set("states", [])
	from anant.services import levels

	rows = levels.detect(workflow, [dict(r) for r in rows])
	for r in rows:
		wf_map.append(
			"states",
			{
				k: r.get(k)
				for k in (
					"workflow_state",
					"stage",
					"start_timer",
					"open_review",
					"review_level",
					"level_label",
					"final_level",
					"checks_must_pass",
					"freeze_points",
					"notify_manager",
				)
			},
		)
	problems = check_map(wf_map)
	wf_map.problems = "\n".join(problems)
	wf_map.fingerprint = fingerprint(workflow)
	wf_map.last_checked = now_datetime()
	if activate and not problems:
		wf_map.status = "Active"
	elif problems:
		# a map with problems cannot stay in use; it goes back to Draft and the problems are shown
		wf_map.status = "Draft"
	elif not wf_map.status or wf_map.status == "Needs review":
		# saved again with nothing wrong: back in use if its workflow is the live one
		wf_map.status = "Active" if frappe.db.get_value("Workflow", workflow, "is_active") else "Draft"
	wf_map.save(ignore_permissions=True)
	if activate and not problems:
		set_workflow_active(workflow)
	if wf_map.status == "Active":
		from anant.services import levels as review_levels

		wf_map.flags.duties_added = review_levels.ensure_review_duty(wf_map)
		from anant.services import backfill

		backfill.enqueue(force=True)  # existing tasks take their stage from the new map
	return wf_map, problems


def set_workflow_active(workflow: str):
	"""ERPNext allows one active workflow per document type; Workflow.on_update deactivates others."""
	wf = frappe.get_doc("Workflow", workflow)
	if not wf.is_active:
		wf.is_active = 1
		wf.save(ignore_permissions=True)
	else:
		wf.create_custom_field_for_workflow_state()  # the state column can be missing on old sites
	# other maps for this company set stay in Draft so they can be switched back later
	for other in frappe.get_all(
		"Anant Workflow Map", filters={"workflow": ["!=", workflow], "status": "Active"}, pluck="name"
	):
		frappe.db.set_value("Anant Workflow Map", other, "status", "Draft")


def on_workflow_update(doc, method=None):
	"""doc_events hook on Workflow: flag maps whose workflow changed in ERPNext."""
	if doc.document_type != "Task":
		return
	fp = fingerprint(doc)
	for m in frappe.get_all(
		"Anant Workflow Map", filters={"workflow": doc.name}, fields=["name", "fingerprint", "status"]
	):
		if m.fingerprint and m.fingerprint != fp and m.status == "Active":
			frappe.db.set_value("Anant Workflow Map", m.name, "status", "Needs review")
			frappe.clear_document_cache("Anant Workflow Map", m.name)


# ---------------------------------------------------------------- next transition for the UI


# Steps Anant offers when the site has no active Task workflow: (from stages, action, to stage,
# who may take it). "team" means the task team or a project manager; "decide" means a project
# manager only.
NO_WORKFLOW_STEPS = (
	((STAGE_NOT_STARTED,), "Start", STAGE_IN_PROGRESS, "team"),
	((STAGE_IN_PROGRESS,), "Submit for Review", STAGE_IN_REVIEW, "team"),
	((STAGE_IN_PROGRESS,), "Mark Complete", STAGE_DONE, "team"),
	((STAGE_IN_REVIEW,), "Approve", STAGE_DONE, "decide"),
	((STAGE_IN_REVIEW,), "Send Back", STAGE_CHANGES, "decide"),
	((STAGE_CHANGES,), "Resubmit", STAGE_IN_REVIEW, "team"),
	(
		(STAGE_NOT_STARTED, STAGE_IN_PROGRESS, STAGE_IN_REVIEW, STAGE_CHANGES),
		"Cancel Task",
		STAGE_CANCELLED,
		"decide",
	),
)


_REASON_WORDS = re.compile(
	r"amend|send back|sent back|send it back|reject|rework|return|change|revis|redo|decline|disapprov|not approv"
)


def _changes_actions() -> set[str]:
	"""Actions an administrator marked as asking for changes on any map (Anant Setup > Workflows)."""
	cached = getattr(frappe.local, "anant_changes_actions", None)
	if cached is None:
		cached = set()
		workflow = active_workflow()
		texts = (
			frappe.get_all(
				"Anant Workflow Map",
				filters={"workflow": workflow, "status": ["in", ["Active", "Needs review"]], "changes_actions": ["is", "set"]},
				pluck="changes_actions",
			)
			if workflow
			else []
		)
		for text in texts:
			cached |= {line.strip().lower() for line in (text or "").splitlines() if line.strip()}
		frappe.local.anant_changes_actions = cached
	return cached


def needs_reason(action: str | None, stage: str | None) -> bool:
	"""Sending work back always needs a written reason (the Amendment Remarks)."""
	name = (action or "").strip().lower()
	return stage == STAGE_CHANGES or bool(_REASON_WORDS.search(name)) or name in _changes_actions()


def _with_reason(steps: list[dict], current_stage: str | None = None) -> list[dict]:
	"""Mark the steps that need a reason. A task already in Changes needed has its reason, so
	steps out of it (passing the amendment on, or going back to work) need none."""
	for t in steps:
		t["needs_reason"] = current_stage != STAGE_CHANGES and needs_reason(t.get("action"), t.get("stage"))
	return steps


def no_workflow_steps(stage: str | None, member: bool, decider: bool, owner: bool = False) -> list[dict]:
	"""Steps for a task on a site with no Task workflow. With reviews on, work goes through review
	before it is done; with reviews off, the team marks it complete."""
	from anant.services.settings import feature_on

	reviews_on = feature_on("enable_reviews")
	stage = stage or STAGE_NOT_STARTED
	out = []
	for from_stages, action, to_stage, who in NO_WORKFLOW_STEPS:
		if stage not in from_stages:
			continue
		if action == "Submit for Review" and not reviews_on:
			continue
		if action == "Mark Complete" and reviews_on:
			continue
		if who == "decide" and not decider and not (owner and to_stage == STAGE_CANCELLED):
			continue
		if who == "team" and not (member or decider):
			continue
		out.append(
			{
				"action": action,
				"next_state": None,
				"stage": to_stage,
				"open_review": to_stage == STAGE_IN_REVIEW and reviews_on,
				"checks_must_pass": False,
			}
		)
	return _with_reason(out, stage)


def no_workflow_step(task, action: str) -> dict:
	"""The step `action` for this task on a site with no workflow, or an error."""
	from anant.constants import DUTY_DECIDE
	from anant.services.duties import has_duty
	from anant.services.team import is_member

	for t in _narrow(task, no_workflow_steps(task.get("anant_stage"), is_member(task), has_duty(DUTY_DECIDE), True)):
		if t["action"] == action:
			return t
	frappe.throw(
		_("'{0}' is not a step you can take on this task now.").format(_(action)),
		title=_("Cannot move task"),
	)


def transitions_for(task) -> list[dict]:
	"""Workflow actions the signed-in user can take now, with the Anant stage they lead to."""
	from frappe.model.workflow import get_transitions

	if not state_field():
		from anant.constants import DUTY_DECIDE
		from anant.services.duties import has_duty
		from anant.services.team import is_member

		return _narrow(task, no_workflow_steps(task.get("anant_stage"), is_member(task), has_duty(DUTY_DECIDE), True))
	if not task_state(task):
		return []
	wf_map = get_map(task.company)
	rows = {r.workflow_state: r for r in (wf_map.states if wf_map else [])}
	try:
		transitions = get_transitions(task)
	except Exception:
		return []
	out = []
	for t in transitions:
		row = rows.get(t.next_state)
		out.append(
			{
				"action": t.action,
				"next_state": t.next_state,
				"stage": row.stage if row else STAGE_IN_PROGRESS,
				"open_review": bool(row and row.open_review),
				"checks_must_pass": bool(row and row.checks_must_pass),
			}
		)
	return _with_reason(_narrow(task, out), task.get("anant_stage"))


def _narrow(task, steps: list[dict]) -> list[dict]:
	"""Keep only the steps this person may take on this task (see step_rules)."""
	from anant.services import step_rules
	from anant.services.team import is_member, task_owner

	user = frappe.session.user
	return step_rules.Rules(user).filter(task, steps, is_member(task, user), task_owner(task) == user)


def _closed_checks():
	from anant.services.checks import CLOSED

	return CLOSED


def transitions_for_many(tasks, user: str | None = None) -> dict[str, list[dict]]:
	"""Actions the user can take on each task, for list screens (My Work, Team Board).

	Loads the workflow, the maps and the user's roles once. Only transitions with a condition need
	the full task, and those are loaded one by one (sites rarely use conditions). Closed tasks and
	tasks stopped by a safety check get no actions.
	"""
	from frappe.model.workflow import is_transition_condition_satisfied

	from anant.constants import CLOSED_STAGES, DUTY_DECIDE
	from anant.services.duties import has_duty

	user = user or frappe.session.user
	names = [t.name for t in tasks]
	out = {name: [] for name in names}
	if not names:
		return out
	stopped = set(
		frappe.get_all(
			"Anant Safety Check",
			filters={"task": ["in", names], "stop_work": 1, "status": ["not in", list(_closed_checks())]},
			pluck="task",
		)
	)
	live = [t for t in tasks if t.get("anant_stage") not in CLOSED_STAGES and t.name not in stopped]
	if not live:
		return out
	from anant.services import step_rules

	decider = has_duty(DUTY_DECIDE, user)
	field = state_field()
	rules = step_rules.Rules(user)
	mine, owned = set(), set()
	for m in frappe.get_all(
		"Anant Task Member",
		filters={"parenttype": "Task", "parent": ["in", [t.name for t in live]], "user": user},
		fields=["parent", "member_role"],
	):
		mine.add(m.parent)
		if m.member_role == "Owner":
			owned.add(m.parent)
	if not field:
		for t in live:
			steps = no_workflow_steps(t.get("anant_stage"), t.name in mine, decider, t.name in owned)
			out[t.name] = rules.filter(t, steps, t.name in mine, t.name in owned)
		return out

	wf = frappe.get_cached_doc("Workflow", active_workflow())
	roles = set(frappe.get_roles(user))
	by_state: dict[str, list] = {}
	for tr in wf.transitions:
		if user == "Administrator" or tr.allowed in roles:
			by_state.setdefault(tr.state, []).append(tr)
	maps: dict = {}
	rows_by_company: dict = {}
	need_owner = any(not tr.allow_self_approval for trs in by_state.values() for tr in trs)
	owners = (
		dict(frappe.get_all("Task", filters={"name": ["in", [t.name for t in live]]}, fields=["name", "owner"], as_list=True))
		if need_owner
		else {}
	)
	companies = (
		dict(frappe.get_all("Task", filters={"name": ["in", [t.name for t in live]]}, fields=["name", "company"], as_list=True))
	)
	for t in live:
		state = t.get("workflow_state")
		candidates = by_state.get(state) or []
		if not candidates:
			continue
		company = companies.get(t.name)
		if company not in rows_by_company:
			maps[company] = get_map(company)
			rows_by_company[company] = {r.workflow_state: r for r in (maps[company].states if maps[company] else [])}
		rows = rows_by_company[company]
		doc = None
		seen = set()
		for tr in candidates:
			if not tr.allow_self_approval and user != "Administrator" and owners.get(t.name) == user:
				continue
			if tr.condition:
				try:
					doc = doc or frappe.get_doc("Task", t.name)
					if not is_transition_condition_satisfied(tr, doc):
						continue
				except Exception:
					continue
			if tr.action in seen:
				continue
			seen.add(tr.action)
			row = rows.get(tr.next_state)
			out[t.name].append(
				{
					"action": tr.action,
					"next_state": tr.next_state,
					"stage": row.stage if row else STAGE_IN_PROGRESS,
					"open_review": bool(row and row.open_review),
					"checks_must_pass": bool(row and row.checks_must_pass),
				}
			)
		out[t.name] = _with_reason(rules.filter(t, out[t.name], t.name in mine, t.name in owned, companies.get(t.name)), t.get("anant_stage"))
	return out


def run_step(task_name: str, action: str):
	"""Take an ERPNext workflow step on a task.

	In ERPNext the role on a transition decides who may take it, but saving the task also needs
	Task write permission. Custom reviewer roles (Tech Lead, Client Reviewer) often have the role on
	the transition and no write on Task. When the workflow itself offers this step to the user,
	the save goes ahead without the write check; the workflow's own rules (roles, conditions, self
	approval) and Anant's task rules still run."""
	from frappe.model.workflow import apply_workflow, get_transitions

	doc = frappe.get_doc("Task", task_name)
	if not frappe.has_permission("Task", "write", doc):
		offered = {t.action for t in get_transitions(doc)}
		if action not in offered:
			frappe.throw(_("You cannot take the step '{0}' on this task.").format(_(action)), frappe.PermissionError)
		doc.flags.ignore_permissions = True
	return apply_workflow(doc, action)


def apply_to_stage(task, stage: str, required: bool = True) -> bool:
	"""Move the task to `stage`: with a workflow, apply the first action the user may take that
	leads there; with no workflow, set the matching ERPNext Task status."""
	if not task_state(task):
		if stage not in STAGE_TASK_STATUS:
			return False
		if task.anant_stage != stage:
			task.anant_stage = stage  # validate turns this into the matching Task status
			# a delegate (checked by check_delegation) may have no Task write of their own
			task.save(ignore_permissions=bool(frappe.flags.get("anant_acting_for")))
		return True
	for t in transitions_for(task):
		if t["stage"] == stage:
			run_step(task.name, t["action"])
			return True
	if required:
		frappe.throw(
			_("The task workflow has no step from '{0}' to a '{1}' state that you can use.").format(
				task_state(task), _(stage)
			)
		)
	return False
