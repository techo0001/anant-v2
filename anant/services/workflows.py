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

	This never changes which workflow is live and never copies one: a migrate must not swap a
	site's approval workflow behind the administrator's back.

	- If the active workflow has steps whose conditions cannot run on this site (for example rules
	  that read Anant v1 records), its maps are marked "Needs review" and the problem is logged.
	  Anant Setup lists the broken steps; the administrator makes a working copy and switches to
	  it there.
	- If the workflow in use has no Anant map yet, map its states with the suggested stages.
	Maps an administrator already made are left alone.
	"""
	active = active_workflow()
	if not active:
		return {"workflow": None}
	broken = broken_conditions(frappe.get_doc("Workflow", active))
	if broken:
		for name in frappe.get_all(
			"Anant Workflow Map", filters={"workflow": active, "status": "Active"}, pluck="name"
		):
			frappe.db.set_value("Anant Workflow Map", name, "status", "Needs review")
		frappe.log_error(
			title="Anant: the task workflow has steps that cannot run on this site",
			message=f"{active}:\n" + "\n".join(broken),
		)
		return {"workflow": active, "broken": broken}
	if frappe.db.exists(
		"Anant Workflow Map", {"workflow": active, "status": ["in", ["Active", "Needs review"]]}
	):
		return {"workflow": active}
	name = frappe.db.get_value("Anant Workflow Map", {"workflow": active, "company": ["is", "not set"]}, "name")
	rows = (
		[r.as_dict() for r in frappe.get_doc("Anant Workflow Map", name).states]
		if name
		else workflow_rows(active)
	)
	# the workflow is already the live one: saving its map does not switch anything
	_map, problems = save_map(active, rows, None, activate=True)
	if problems:
		frappe.log_error(
			title="Anant could not start using a workflow on its own",
			message=f"{active}:\n" + "\n".join(problems),
		)
	return {"workflow": active, "problems": problems}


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


def state_update_values(state, doc=None) -> dict:
	"""The field values a workflow state sets (its "Update Field"), worked out the way ERPNext's
	own workflow buttons do. A value marked "Evaluate as expression" needs the task to work it
	out: without one it is left out rather than written as the expression's text."""
	from frappe.model.workflow import evaluate_workflow_value, get_workflow

	out = {}
	for r in get_workflow("Task").states:
		if r.state != state or not r.update_field:
			continue
		if r.get("evaluate_as_expression"):
			if doc is None:
				continue
			out[r.update_field] = evaluate_workflow_value(r.update_value, 1, doc)
		else:
			out[r.update_field] = r.update_value
	return out


def _apply_state_update(doc, state):
	for field, value in state_update_values(state, doc).items():
		doc.set(field, value)


# ---------------------------------------------------------------- what each state means

# ERPNext Workflow State "style" -> Frappe indicator colour
STATE_STYLE_COLORS = {
	"Primary": "blue",
	"Info": "purple",
	"Success": "green",
	"Warning": "orange",
	"Danger": "red",
	"Inverse": "darkgrey",
}

FLAG_FIELDS = ("is_closed", "is_cancelled", "is_rework")


def _flag(row, key) -> bool:
	return bool(cint(row.get(key) if hasattr(row, "get") else getattr(row, key, 0)))


def derive_stage(row, is_start: bool | None = None) -> str:
	"""The Anant stage (kept for older reports and code) worked out from a map row's ticks."""
	if _flag(row, "is_cancelled"):
		return STAGE_CANCELLED
	if _flag(row, "is_closed"):
		return STAGE_DONE
	if _flag(row, "is_rework"):
		return STAGE_CHANGES
	if _flag(row, "open_review") or _flag(row, "checks_must_pass"):
		return STAGE_IN_REVIEW
	if _flag(row, "start_timer") or is_start is False:
		return STAGE_IN_PROGRESS
	return STAGE_NOT_STARTED


def flags_from_stage(stage: str | None) -> dict:
	"""The ticks a row gets from an older stage value (maps made before the ticks existed)."""
	return {
		"is_closed": int(stage == STAGE_DONE),
		"is_cancelled": int(stage == STAGE_CANCELLED),
		"is_rework": int(stage == STAGE_CHANGES),
	}


def _row_flags(row) -> dict:
	"""A row's ticks, filled from its stage when it has none (older maps)."""
	flags = {k: int(_flag(row, k)) for k in FLAG_FIELDS}
	if not any(flags.values()):
		flags = flags_from_stage(row.get("stage") if hasattr(row, "get") else None)
	return flags


def state_color(style: str | None, row=None) -> str:
	if style and style in STATE_STYLE_COLORS:
		return STATE_STYLE_COLORS[style]
	if row is None:
		return "gray"
	flags = _row_flags(row)
	if flags["is_cancelled"]:
		return "light-gray"
	if flags["is_closed"]:
		return "green"
	if flags["is_rework"]:
		return "orange"
	if _flag(row, "open_review") or _flag(row, "checks_must_pass"):
		return "purple"
	if _flag(row, "start_timer"):
		return "blue"
	return "gray"


# ERPNext's own Task statuses, used when no Task workflow is active
NO_WORKFLOW_STATES = (
	{"name": "Open", "color": "gray", "is_start": True},
	{"name": "Working", "color": "blue", "start_timer": True},
	{"name": "Changes needed", "color": "orange", "is_rework": True},
	{"name": "Pending Review", "color": "purple", "open_review": True, "review_level": 1, "final_level": True},
	{"name": "Completed", "color": "green", "is_closed": True},
	{"name": "Cancelled", "color": "light-gray", "is_cancelled": True},
)
_META_KEYS = (
	"is_start",
	"is_closed",
	"is_cancelled",
	"is_rework",
	"open_review",
	"final_level",
	"checks_must_pass",
	"start_timer",
	"notify_manager",
)


def states_meta(company: str | None = None, workflow: str | None = None) -> list[dict]:
	"""The states of the active (or given) Task workflow in workflow order, with their ERPNext
	colours, what they mean to Anant and the roles that act in them. With no workflow, ERPNext's
	own Task statuses."""
	workflow = workflow or active_workflow()
	if not workflow or (workflow == active_workflow() and not state_field()):
		out = []
		for idx, s in enumerate(NO_WORKFLOW_STATES):
			d = {k: bool(s.get(k)) for k in _META_KEYS}
			d.update(
				name=s["name"],
				color=s["color"],
				style="",
				review_level=cint(s.get("review_level")),
				roles=[],
				meaning=NO_WORKFLOW_MEANINGS.get(s["name"]),
				flow_index=idx,
				reachable=True,
				leads_to=[],
			)
			out.append(d)
		return out
	cache = getattr(frappe.local, "anant_states_meta", None)
	if cache is None:
		cache = frappe.local.anant_states_meta = {}
	key = (workflow, company)
	if key in cache:
		return [dict(x) for x in cache[key]]
	wf = frappe.get_cached_doc("Workflow", workflow)
	wf_map = get_map(company, workflow) or _any_map(workflow, company)
	rows = {r.workflow_state: r for r in wf_map.states} if wf_map else {r["workflow_state"]: frappe._dict(r) for r in suggested_rows(workflow)}
	names = [s.state for s in wf.states]
	styles = dict(
		frappe.get_all("Workflow State", filters={"name": ["in", names or [""]]}, fields=["name", "style"], as_list=True)
	)
	cancelled = {n for n, r in rows.items() if _row_flags(r)["is_cancelled"]}
	flow = flow_order(wf)
	out = []
	for idx, s in enumerate(wf.states):
		mapped = s.state in rows
		row = rows.get(s.state) or frappe._dict(workflow_state=s.state)
		flags = _row_flags(row)
		roles = sorted({t.allowed for t in wf.transitions if t.state == s.state and t.next_state not in cancelled})
		if mapped and not row.get("stage"):
			base = row.as_dict() if hasattr(row, "as_dict") else dict(row)
			row = frappe._dict(base, stage=STAGE_NOT_STARTED if idx == 0 else STAGE_IN_PROGRESS)
		out.append(
			{
				"name": s.state,
				"color": state_color(styles.get(s.state), row),
				"style": styles.get(s.state) or "",
				"is_start": idx == 0,
				"is_closed": bool(flags["is_closed"]),
				"is_cancelled": bool(flags["is_cancelled"]),
				"is_rework": bool(flags["is_rework"]),
				"open_review": _flag(row, "open_review"),
				"review_level": cint(row.get("review_level")),
				"final_level": _flag(row, "final_level"),
				"checks_must_pass": _flag(row, "checks_must_pass"),
				"start_timer": _flag(row, "start_timer"),
				"notify_manager": _flag(row, "notify_manager"),
				"roles": roles,
				# what the state means to Anant (None: not set up yet), and where it sits in the flow
				"meaning": meaning_of(row) if mapped else None,
				"flow_index": flow[s.state][0],
				"reachable": flow[s.state][1],
				"leads_to": list(dict.fromkeys(t.next_state for t in wf.transitions if t.state == s.state)),
			}
		)
	cache[key] = out
	return [dict(x) for x in out]


NO_WORKFLOW_MEANINGS = {
	"Open": "To do",
	"Working": "Working",
	"Changes needed": "Changes needed",
	"Pending Review": "Final decision",
	"Completed": "Done",
	"Cancelled": "Cancelled",
}


def flow_order(wf) -> dict[str, tuple[int, bool]]:
	"""Each state's place along the workflow (the order work reaches it from the first state, then
	the order it is listed in) and whether any step leads to it at all."""
	start = wf.states[0].state if wf.states else None
	depth = {start: 0} if start else {}
	queue = [start] if start else []
	while queue:
		cur = queue.pop(0)
		for t in wf.transitions:
			if t.state == cur and t.next_state not in depth:
				depth[t.next_state] = depth[cur] + 1
				queue.append(t.next_state)
	listed = {s.state: i for i, s in enumerate(wf.states)}
	ranked = sorted(listed, key=lambda st: (st not in depth, depth.get(st, 0), listed[st]))
	return {st: (i, st in depth) for i, st in enumerate(ranked)}


def _any_map(workflow: str, company: str | None = None):
	"""Any saved map of a workflow (Draft too), for showing a workflow that is not in use."""
	for comp in ([company] if company else []) + [None]:
		name = frappe.db.get_value("Anant Workflow Map", {"workflow": workflow, "company": comp or ["is", "not set"]}, "name")
		if name:
			return frappe.get_cached_doc("Anant Workflow Map", name)
	return None


def clear_meta_cache():
	frappe.local.anant_states_meta = None


def task_display_state(task, meta=None) -> str:
	"""The task's state as people see it: the workflow state, or ERPNext's Task status."""
	field = state_field()
	if field:
		state = task.get(field) or task.get("workflow_state")
		if state:
			return state
	if task.get("anant_stage") == STAGE_CHANGES and task.get("status") in ("Working", "Open", "Overdue", None):
		return "Changes needed"
	status = task.get("status") or "Open"
	return "Working" if status == "Overdue" else status


def _names(company, workflow, test) -> set[str]:
	return {m["name"] for m in states_meta(company, workflow) if test(m)}


def closed_state_names(company=None, workflow=None) -> set[str]:
	return _names(company, workflow, lambda m: m["is_closed"] or m["is_cancelled"])


def done_state_names(company=None, workflow=None) -> set[str]:
	return _names(company, workflow, lambda m: m["is_closed"] and not m["is_cancelled"])


def cancelled_state_names(company=None, workflow=None) -> set[str]:
	return _names(company, workflow, lambda m: m["is_cancelled"])


def rework_state_names(company=None, workflow=None) -> set[str]:
	return _names(company, workflow, lambda m: m["is_rework"])


def review_state_names(company=None, workflow=None) -> set[str]:
	return _names(company, workflow, lambda m: m["open_review"])


def is_closed_state(row) -> bool:
	return bool(row) and bool(_row_flags(row)["is_closed"] or _row_flags(row)["is_cancelled"])


def is_cancelled_state(row) -> bool:
	return bool(row) and bool(_row_flags(row)["is_cancelled"])


def is_rework_state(row) -> bool:
	return bool(row) and bool(_row_flags(row)["is_rework"])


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
	fields = ["name", "is_active", "modified"]
	if frappe.get_meta("Workflow").has_field("anant_template"):
		fields.append("anant_template as is_template")
	rows = frappe.get_all("Workflow", filters={"document_type": "Task"}, fields=fields, order_by="is_active desc, modified desc")
	for r in rows:
		r.is_template = cint(r.get("is_template"))
	return rows


_CANCEL_RE = re.compile(r"cancel|abandon|drop|void")
_CLOSED_RE = re.compile(r"done|complete|approved|closed|finish|accept")
_REWORK_RE = re.compile(r"change|amend|rework|reject|return|sent back|revis|fix")
_CHECK_RE = re.compile(r"check|inspect|qc|safety")
_REVIEW_RE = re.compile(r"review|submit|pending|await|approval|verif")
_WORK_RE = re.compile(r"progress|working|start|ongoing|active|doing")


def suggested_rows(workflow: str) -> list[dict]:
	"""What each state of a workflow probably means, read from ERPNext's own workflow: the state's
	document status and the Task status it sets, then its name."""
	wf = frappe.get_doc("Workflow", workflow)
	rows = []
	for s in wf.states:
		name = (s.state or "").lower()
		value = s.update_value if s.update_field == "status" else None
		cancelled = str(s.doc_status) == "2" or value == "Cancelled" or bool(_CANCEL_RE.search(name))
		closed = not cancelled and (value == "Completed" or bool(_CLOSED_RE.search(name)))
		rows.append({"workflow_state": s.state, "is_cancelled": int(cancelled), "is_closed": int(closed), "_value": value})
	# a closed-looking state with a step on to another closed state (Approved -> Completed) is a
	# hop before the end: as closed it would hide that last step
	closed_states = {r["workflow_state"] for r in rows if r["is_closed"]}
	for r in rows:
		if r["is_closed"] and any(
			t.state == r["workflow_state"] and t.next_state != t.state and t.next_state in closed_states
			for t in wf.transitions
		):
			r["is_closed"], r["_hop"] = 0, True
	for i, r in enumerate(rows):
		name = r["workflow_state"].lower()
		value = r.pop("_value")
		hop = r.pop("_hop", False)
		plain = not (r["is_closed"] or r["is_cancelled"])
		r["is_rework"] = int(plain and not hop and bool(_REWORK_RE.search(name)))
		plain = plain and not r["is_rework"] and not hop
		r["checks_must_pass"] = int(plain and bool(_CHECK_RE.search(name)))
		plain = plain and not r["checks_must_pass"]
		r["open_review"] = int(plain and (value == "Pending Review" or bool(_REVIEW_RE.search(name))))
		plain = plain and not r["open_review"]
		r["start_timer"] = int(plain and i > 0 and (value == "Working" or bool(_WORK_RE.search(name))))
		r["notify_manager"] = int(bool(r["open_review"] or r["is_closed"] or hop))
		r["level_label"] = ""
		r["stage"] = derive_stage(r, is_start=i == 0)
	return rows


# ---------------------------------------------------------------- meanings kept on the workflow
#
# A customer says what each state and step means in ERPNext's own Workflow builder (custom fields
# that install.py adds). Anant's map is filled from them, and saving a map in Anant Setup writes
# them back, so both screens always agree. Name-based guesses (suggested_rows, the reason words)
# are only used where nothing has been set.

MEANINGS = ("To do", "Working", "Review", "Final decision", "Inspections", "Changes needed", "Done", "Cancelled")
MEANING_FLAGS = {
	"To do": {},
	"Working": {"start_timer": 1},
	"Review": {"open_review": 1},
	"Final decision": {"open_review": 1, "final_level": 1},
	"Inspections": {"checks_must_pass": 1},
	"Changes needed": {"is_rework": 1},
	"Done": {"is_closed": 1},
	"Cancelled": {"is_cancelled": 1},
}
REASON_YES = "Ask for a reason"
REASON_NO = "No reason"
_ROW_FLAGS = ("start_timer", "is_closed", "is_cancelled", "is_rework", "open_review", "final_level", "checks_must_pass")


def meanings_supported() -> bool:
	"""The custom fields exist (they are added on install and migrate)."""
	return frappe.get_meta("Workflow Document State").has_field("anant_meaning")


def has_meanings(wf) -> bool:
	if isinstance(wf, str):
		wf = frappe.get_doc("Workflow", wf)
	return meanings_supported() and any(s.get("anant_meaning") for s in wf.states)


def meaning_of(row, final: bool | None = None) -> str:
	"""The meaning a map row stands for. final: whether the row is the final review level."""
	flags = _row_flags(row)
	if flags["is_cancelled"]:
		return "Cancelled"
	if flags["is_closed"]:
		return "Done"
	if flags["is_rework"]:
		return "Changes needed"
	if _flag(row, "open_review"):
		return "Final decision" if (final if final is not None else _flag(row, "final_level")) else "Review"
	if _flag(row, "checks_must_pass"):
		return "Inspections"
	if _flag(row, "start_timer"):
		return "Working"
	stage = row.get("stage") if hasattr(row, "get") else None
	return "To do" if stage in (None, "", STAGE_NOT_STARTED) else "Working"


def workflow_rows(workflow: str) -> list[dict]:
	"""Map rows for a workflow: from the meanings set on it in ERPNext, or (when none are set yet)
	the suggestions read from its state names. With meanings set, a state without one is left out,
	so the map reports it as not set up instead of guessing."""
	wf = frappe.get_doc("Workflow", workflow)
	if not has_meanings(wf):
		return suggested_rows(workflow)
	rows = []
	for i, s in enumerate(wf.states):
		meaning = s.get("anant_meaning")
		if meaning not in MEANING_FLAGS:
			continue
		r = {k: 0 for k in _ROW_FLAGS}
		r.update(MEANING_FLAGS[meaning])
		r.update(
			workflow_state=s.state,
			level_label=s.get("anant_level_label") or "",
			notify_manager=cint(s.get("anant_notify_manager")),
			review_level=0,
			freeze_points=0,
		)
		r["stage"] = derive_stage(r, is_start=None if meaning == "To do" else i == 0)
		rows.append(r)
	from anant.services import levels

	finals = [r["workflow_state"] for r in rows if r["final_level"]]
	rows = levels.detect(workflow, rows, force=True)
	if finals:
		# the state the customer marked "Final decision" ends the round, wherever it is
		for r in rows:
			r["final_level"] = 1 if r["workflow_state"] == finals[-1] else 0
	for r in rows:
		r["level_label"] = (wf_state_label(wf, r["workflow_state"]) or "") if r.get("open_review") else ""
	return rows


def wf_state_label(wf, state: str) -> str | None:
	for s in wf.states:
		if s.state == state:
			return s.get("anant_level_label")
	return None


def write_meanings(wf_map, changes_actions: str | None = None):
	"""Write an all-companies map onto its workflow's states (and the steps an administrator listed
	as asking for changes), so the ERPNext Workflow builder shows what Anant uses. Written straight
	to the rows: saving the workflow again would mark the map changed."""
	if not wf_map or wf_map.get("company") or not meanings_supported():
		return
	from anant.services import levels

	wf = frappe.get_doc("Workflow", wf_map.workflow)
	rows = {r.workflow_state: r for r in wf_map.states}
	for s in wf.states:
		row = rows.get(s.state)
		if row is None:
			continue
		values = {
			"anant_meaning": meaning_of(row, final=levels.is_final(row, wf_map) if row.open_review else False),
			"anant_level_label": (row.level_label or None) if row.open_review else None,
			"anant_notify_manager": cint(row.notify_manager),
		}
		if any((s.get(k) or None) != (v or None) for k, v in values.items()):
			frappe.db.set_value("Workflow Document State", s.name, values, update_modified=False)
	if changes_actions is not None:
		listed = {line.strip().lower() for line in changes_actions.splitlines() if line.strip()}
		for t in wf.transitions:
			name = (t.action or "").strip().lower()
			if name in listed and t.get("anant_reason") != REASON_YES:
				frappe.db.set_value("Workflow Transition", t.name, "anant_reason", REASON_YES, update_modified=False)
			elif name not in listed and t.get("anant_reason") == REASON_YES and not _REASON_WORDS.search(name):
				# it was only asking for a reason because it was listed here before
				frappe.db.set_value("Workflow Transition", t.name, "anant_reason", None, update_modified=False)
	frappe.clear_document_cache("Workflow", wf.name)
	frappe.local.anant_reason_overrides = None


def backfill_meanings():
	"""Workflows with an all-companies Anant map but no meanings yet get them from the map."""
	if not meanings_supported():
		return
	for m in frappe.get_all("Anant Workflow Map", filters={"company": ["is", "not set"]}, fields=["name", "workflow", "changes_actions"]):
		if not frappe.db.exists("Workflow", m.workflow) or has_meanings(m.workflow):
			continue
		write_meanings(frappe.get_doc("Anant Workflow Map", m.name), m.changes_actions or None)


def sync_map_from_workflow(wf) -> bool:
	"""After the workflow was saved in ERPNext: bring its live all-companies map in step with the
	meanings set there. Returns False (the map is then marked for review) when the workflow has no
	meanings, no live map, or would leave a state not set up. Never stops the workflow from saving."""
	if not has_meanings(wf):
		return False
	name = frappe.db.get_value(
		"Anant Workflow Map",
		{"workflow": wf.name, "company": ["is", "not set"], "status": ["in", ["Active", "Needs review"]]},
		"name",
	)
	if not name:
		return False
	try:
		rows = workflow_rows(wf.name)
		probe = frappe.new_doc("Anant Workflow Map")
		probe.workflow = wf.name
		for r in rows:
			probe.append("states", {k: r.get(k) for k in MAP_ROW_FIELDS})
		if check_map_fatal(probe):
			return False
		status = frappe.db.get_value("Anant Workflow Map", name, "status")
		save_map(wf.name, rows, None, activate=status == "Active" and bool(wf.is_active))
		return True
	except Exception:
		frappe.log_error(title=f"Anant could not update its map from workflow {wf.name}")
		return False


def _reason_overrides() -> dict[str, bool]:
	"""Steps of the live workflow set to ask (or not ask) for a reason in ERPNext, by action name."""
	cached = getattr(frappe.local, "anant_reason_overrides", None)
	if cached is not None:
		return cached
	out: dict[str, bool] = {}
	workflow = active_workflow()
	if (
		workflow
		and frappe.get_meta("Workflow Transition").has_field("anant_reason")
		and frappe.db.exists("Anant Workflow Map", {"workflow": workflow, "status": ["in", ["Active", "Needs review"]]})
	):
		votes: dict[str, list[bool]] = {}
		for t in frappe.get_cached_doc("Workflow", workflow).transitions:
			if t.get("anant_reason") in (REASON_YES, REASON_NO):
				votes.setdefault((t.action or "").strip().lower(), []).append(t.anant_reason == REASON_YES)
		out = {a: any(v) for a, v in votes.items()}
	frappe.local.anant_reason_overrides = out
	return out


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
	passed = {s for s, r in rows.items() if _row_flags(r)["is_closed"]}
	start = wf.states[0].state if wf.states else None
	incoming: dict[str, set] = {}
	for t in wf.transitions:
		incoming.setdefault(t.next_state, set()).add(t.state)
	changed = True
	while changed:
		changed = False
		for state, row in rows.items():
			flags = _row_flags(row)
			if state in gated or state == start or any(flags.values()) or row.stage in (STAGE_CHANGES, STAGE_DONE, STAGE_CANCELLED):
				continue
			sources = incoming.get(state, set())
			if sources and sources <= gated | passed:
				gated.add(state)
				changed = True
	return gated


def check_map_fatal(wf_map) -> list[str]:
	"""Problems that stop a map from being used, because saving tasks would fail."""
	wf = frappe.get_doc("Workflow", wf_map.workflow)
	if wf.document_type != "Task":
		return [_("Workflow {0} is not for Tasks.").format(wf.name)]
	problems = []
	mapped = {r.workflow_state: r for r in wf_map.states}
	for s in wf.states:
		if s.state not in mapped:
			problems.append(_("State '{0}' is not set up in Anant yet.").format(s.state))
	for state in mapped:
		if state not in {s.state for s in wf.states}:
			problems.append(_("State '{0}' is no longer in the workflow.").format(state))
	problems.extend(broken_conditions(wf))
	return problems


def check_map_flaws(wf_map) -> list[str]:
	"""Advice about the workflow, in plain words. These never stop a workflow from being used."""
	flaws = []
	if not wf_map or not wf_map.get("workflow"):
		return flaws
	wf = frappe.get_cached_doc("Workflow", wf_map.workflow)
	rows = {r.workflow_state: r for r in wf_map.states}
	flags = {s: _row_flags(r) for s, r in rows.items()}
	done_states = {s for s, f in flags.items() if f["is_closed"] and not f["is_cancelled"]}
	ended = {s for s, f in flags.items() if f["is_closed"] or f["is_cancelled"]}
	if not done_states:
		flaws.append(_("No state is ticked as Closed (done), so tasks could never finish."))
	exits = {t.state for t in wf.transitions}
	for s in wf.states:
		if s.state not in ended and s.state not in exits:
			flaws.append(_("'{0}' has no step out of it, so tasks there would be stuck.").format(s.state))
	start = wf.states[0].state if wf.states else None
	reached = {start} if start else set()
	queue = [start] if start else []
	while queue:
		cur = queue.pop(0)
		for t in wf.transitions:
			if t.state == cur and t.next_state not in reached:
				reached.add(t.next_state)
				queue.append(t.next_state)
	for s in wf.states:
		if s.state not in reached:
			flaws.append(_("No step leads to '{0}', so tasks can never get there.").format(s.state))
	for t in wf.transitions:
		r = rows.get(t.state)
		if r is None or r.open_review or t.state in ended:
			continue
		if not cint(t.allow_self_approval):
			flaws.append(
				_(
					"Step '{0}' from '{1}' does not allow self approval, so people cannot take it on tasks "
					"they created themselves. Tick 'Allow Self Approval' on it in the workflow if they should."
				).format(t.action, t.state)
			)
	gated = gated_states(wf, wf_map)
	if gated:
		for t in wf.transitions:
			if t.next_state in done_states and t.state not in gated | done_states:
				flaws.append(
					_("'{0}' can go straight to '{1}' without passing a review or inspection.").format(t.state, t.next_state)
				)
	review_roles = set()
	for r in wf_map.states:
		if r.open_review:
			review_roles |= {t.allowed for t in wf.transitions if t.state == r.workflow_state and t.next_state not in ended - done_states}
	for role in sorted(review_roles):
		if role in ("All", "Administrator", "System Manager"):
			continue
		holders = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent", distinct=True)
		if not frappe.db.count("User", {"name": ["in", holders or [""]], "enabled": 1, "user_type": "System User"}):
			flaws.append(_("Nobody has the role '{0}' yet, so nobody can act at its review step.").format(role))
	edit_roles = {s.state: s.allow_edit for s in wf.states}
	no_edit: dict[str, list[str]] = {}  # one line per role, listing its steps
	for t in wf.transitions:
		if (
			edit_roles.get(t.state)
			and t.allowed != edit_roles[t.state]
			and t.allowed not in ("All", "Desk User")
			and edit_roles[t.state] not in ("All", "Desk User")
		):
			step = f"'{t.action}' from '{t.state}'"
			if step not in no_edit.setdefault(t.allowed, []):
				no_edit[t.allowed].append(step)
	for role, steps in no_edit.items():
		flaws.append(
			_(
				"People with the role '{0}' cannot edit tasks in ERPNext where they take these steps, so they "
				"should take them from Anant's screens (Review Queue or the task drawer): {1}."
			).format(role, ", ".join(steps))
		)
	seen = set()
	return [f for f in flaws if not (f in seen or seen.add(f))]


def check_map(wf_map) -> list[str]:
	"""Problems that stop a map from being used (see check_map_fatal). Kept for older callers."""
	return check_map_fatal(wf_map)


def check_map_warnings(wf_map) -> list[str]:
	"""Advice about the workflow (see check_map_flaws). Kept for older callers."""
	return check_map_flaws(wf_map)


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
			and not hasattr(_task_class(), field)
		):
			return _("it reads the Task field '{0}', which is not on this site").format(field)
	return None


def _task_class():
	try:
		from frappe.model.base_document import get_controller

		return get_controller("Task")
	except Exception:
		return frappe.model.document.Document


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


def working_copy(workflow: str, name: str | None = None) -> str:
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
	if name:
		name = name.strip()
		if frappe.db.exists("Workflow", name):
			frappe.throw(_("A workflow named {0} already exists.").format(name))
	else:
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


def normalise_rows(workflow: str, rows: list[dict]) -> list[dict]:
	"""Fill in each row's ticks and stage. Rows with ticks keep them and their stage is worked out
	from them; rows with only a stage (older callers and maps) get the ticks from the stage."""
	wf = frappe.get_cached_doc("Workflow", workflow)
	start = wf.states[0].state if wf.states else None
	out = []
	for r in rows:
		r = dict(r)
		if any(cint(r.get(k)) for k in FLAG_FIELDS):
			for k in FLAG_FIELDS:
				r[k] = cint(r.get(k))
			r["stage"] = derive_stage(r, is_start=r.get("workflow_state") == start)
		elif r.get("stage") in STAGES:
			r.update(flags_from_stage(r["stage"]))
		else:
			for k in FLAG_FIELDS:
				r[k] = 0
			r["stage"] = derive_stage(r, is_start=r.get("workflow_state") == start)
		out.append(r)
	return out


MAP_ROW_FIELDS = (
	"workflow_state",
	"stage",
	"start_timer",
	"is_closed",
	"is_cancelled",
	"is_rework",
	"open_review",
	"review_level",
	"level_label",
	"final_level",
	"checks_must_pass",
	"freeze_points",
	"notify_manager",
)


def map_problems_text(fatal: list[str], flaws: list[str]) -> str:
	return "\n".join(list(fatal) + [_("Advice: {0}").format(f) for f in flaws])


def save_map(
	workflow: str,
	rows: list[dict],
	company: str | None = None,
	activate: bool = False,
	changes_actions: str | None = None,
	flaw_check_enabled: int | None = None,
	grant_decide_duty_on_final: int | None = None,
):
	"""Create or update the map for (workflow, company). Returns (map, problems), where problems
	are the ones that stop the map from being used. Advice from the flaw check is kept on the map
	(wf_map.flags.flaws) and never stops it."""
	name = frappe.db.get_value(
		"Anant Workflow Map", {"workflow": workflow, "company": company or ["is", "not set"]}, "name"
	)
	wf_map = frappe.get_doc("Anant Workflow Map", name) if name else frappe.new_doc("Anant Workflow Map")
	wf_map.workflow = workflow
	wf_map.company = company
	if changes_actions is not None:
		wf_map.changes_actions = changes_actions
		frappe.local.anant_changes_actions = None
	if flaw_check_enabled is not None:
		wf_map.flaw_check_enabled = cint(flaw_check_enabled)
	if grant_decide_duty_on_final is not None:
		wf_map.grant_decide_duty_on_final = cint(grant_decide_duty_on_final)
	wf_map.flags.all_companies = not company
	wf_map.set("states", [])
	from anant.services import levels

	rows = levels.detect(workflow, normalise_rows(workflow, rows))
	for r in rows:
		wf_map.append("states", {k: r.get(k) for k in MAP_ROW_FIELDS})
	problems = check_map_fatal(wf_map)
	flaws = check_map_flaws(wf_map) if cint(wf_map.flaw_check_enabled) else []
	wf_map.problems = map_problems_text(problems, flaws)
	wf_map.flags.checked = (problems, flaws)  # validate need not check again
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
	wf_map.flags.flaws = flaws
	clear_meta_cache()
	if not company and not problems:
		write_meanings(wf_map, changes_actions)
	if activate and not problems:
		# switching the workflow on saves it; its hook must not load this map again mid-save
		frappe.flags.anant_saving_map = True
		try:
			set_workflow_active(workflow)
		finally:
			frappe.flags.anant_saving_map = False
		sync_kanban_board(workflow)
	if wf_map.status == "Active":
		from anant.services import levels as review_levels

		# duties are proposed, never granted as a side effect of saving a map (or of a migrate)
		wf_map.flags.duties_proposed = review_levels.review_duty_proposals(wf_map)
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
	frappe.local.anant_reason_overrides = None
	if frappe.flags.get("anant_saving_map"):
		return  # Anant itself is switching this workflow on while saving its map
	# meanings set in the Workflow builder update the all-companies map straight away
	synced = sync_map_from_workflow(doc)
	fp = fingerprint(doc)
	# meanings are set but the map could not follow them (a state left without one): flag it
	unfollowed = not synced and has_meanings(doc)
	for m in frappe.get_all(
		"Anant Workflow Map", filters={"workflow": doc.name}, fields=["name", "fingerprint", "status", "company"]
	):
		if synced and not m.company:
			continue
		if unfollowed and not m.company and m.status == "Active":
			frappe.db.set_value("Anant Workflow Map", m.name, "status", "Needs review")
			frappe.clear_document_cache("Anant Workflow Map", m.name)
			continue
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
	"""Sending work back always needs a written reason (the Amendment Remarks). What the workflow
	says on the step in ERPNext (Reason needed) comes first; only a step left blank is judged by
	its name or the map's "Steps that ask for changes" list."""
	name = (action or "").strip().lower()
	if stage == STAGE_CHANGES:
		return True
	overrides = _reason_overrides()
	if name in overrides:
		return overrides[name]
	return bool(_REASON_WORDS.search(name)) or name in _changes_actions()


_REJECT_WORDS = re.compile(r"reject|declin|disapprov|not approv")


def reason_needed_message(action: str | None) -> str:
	"""What to say when a step that sends work back has no reason: a rejection is not an amendment
	(the dialogs name the box the same way)."""
	name = (action or "").strip()
	if _REJECT_WORDS.search(name.lower()):
		return _("Please enter the reason for rejection.")
	if not name or _REASON_WORDS.search(name.lower()):
		return _("Please enter the reason for amendment.")
	return _("Please enter the reason for '{0}'.").format(_(name))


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
	except frappe.PermissionError:
		return []
	except Exception:
		# a broken condition or state hides every step; keep why, so it can be fixed
		frappe.log_error(title=f"Anant: could not read the workflow steps of {task.name}")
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
			"Anant Safety Inspection",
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
					frappe.log_error(title=f"Anant: the condition on step '{tr.action}' failed for {t.name}")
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


# ---------------------------------------------------------------- switching between workflows

OPEN_TASK_FILTERS = {"status": ["not in", ["Completed", "Cancelled"]], "is_template": 0}


def _task_workflow(workflow: str):
	if not frappe.db.exists("Workflow", workflow):
		frappe.throw(_("Workflow {0} was not found.").format(workflow))
	wf = frappe.get_doc("Workflow", workflow)
	if wf.document_type != "Task":
		frappe.throw(_("Workflow {0} is not for Tasks.").format(workflow))
	return wf


def _map_for_switch(workflow: str, company: str | None = None):
	"""The saved map of a workflow, or one made from the suggestions (not saved)."""
	name = frappe.db.get_value("Anant Workflow Map", {"workflow": workflow, "company": company or ["is", "not set"]}, "name")
	if name:
		return frappe.get_doc("Anant Workflow Map", name)
	from anant.services import levels

	wf_map = frappe.new_doc("Anant Workflow Map")
	wf_map.workflow = workflow
	wf_map.company = company
	for r in levels.detect(workflow, workflow_rows(workflow)):
		wf_map.append("states", {k: r.get(k) for k in MAP_ROW_FIELDS})
	return wf_map


def _current_states(field: str | None) -> dict[str, int]:
	"""Open tasks counted by the value of `field` ("" for none)."""
	if not field or not frappe.db.has_column("Task", field):
		return {"": frappe.db.count("Task", OPEN_TASK_FILTERS)}
	rows = frappe.get_all("Task", filters=OPEN_TASK_FILTERS, fields=[f"{field} as state", {"COUNT": "*", "as": "n"}], group_by=field)
	return {(r.state or ""): r.n for r in rows}


def switch_preview(workflow: str, company: str | None = None) -> dict:
	"""What enabling `workflow` would do: open tasks in states the workflow does not have, open
	tasks with no state yet, and the problems and advice for its map."""
	wf = _task_workflow(workflow)
	target_states = [s.state for s in wf.states]
	new_field = wf.workflow_state_field or "workflow_state"
	current = active_workflow()
	old_field = state_field() if current else None
	counts = _current_states(new_field if old_field is None else old_field)
	conflicts = [
		{"state": st, "count": n} for st, n in sorted(counts.items()) if st and st not in target_states
	]
	empty_count = counts.get("", 0)
	if old_field and old_field != new_field:
		empty_count = _current_states(new_field).get("", 0)
	wf_map = _map_for_switch(workflow, company)
	fatal = check_map_fatal(wf_map)
	flaws = check_map_flaws(wf_map) if cint(wf_map.flaw_check_enabled) else []
	return {
		"workflow": workflow,
		"current_workflow": current,
		"target_states": target_states,
		"default_state": target_states[0] if target_states else None,
		"conflicts": conflicts,
		"empty_count": empty_count,
		"fatal": fatal,
		"flaws": flaws,
	}


def enable_workflow(
	workflow: str, state_mapping: dict | None = None, company: str | None = None, skip_flaw_check: bool = False
) -> dict:
	"""Switch Anant (and ERPNext) to `workflow`. Open tasks in states the workflow does not have
	move to the states given in `state_mapping`; open tasks with no state get its first state."""
	from anant.services import activity, levels

	wf = _task_workflow(workflow)
	target_states = [s.state for s in wf.states]
	state_mapping = {k: v for k, v in (state_mapping or {}).items() if k and v}
	for new_st in state_mapping.values():
		if new_st not in target_states:
			frappe.throw(_("'{0}' is not a state of {1}.").format(new_st, workflow))
	preview = switch_preview(workflow, company)
	if preview["fatal"]:
		frappe.throw(
			_("{0} cannot be used yet:<br>{1}").format(workflow, "<br>".join(frappe.utils.escape_html(p) for p in preview["fatal"])),
			frappe.ValidationError,
		)
	missing = [c["state"] for c in preview["conflicts"] if c["state"] not in state_mapping]
	if missing:
		frappe.throw(
			_("Choose where the open tasks in these states should go: {0}").format(", ".join(missing)),
			frappe.ValidationError,
		)
	old_field = state_field() if active_workflow() else None
	wf_map = _map_for_switch(workflow, company)
	rows = [r.as_dict() for r in wf_map.states]
	wf_map, problems = save_map(workflow, rows, company, activate=True)
	if problems:
		frappe.throw("<br>".join(frappe.utils.escape_html(p) for p in problems), frappe.ValidationError)
	frappe.clear_cache(doctype="Task")
	clear_meta_cache()
	new_field = state_field() or wf.workflow_state_field or "workflow_state"
	flaws = [] if (skip_flaw_check or not cint(wf_map.flaw_check_enabled)) else (wf_map.flags.get("flaws") or [])
	stage_of = {r.workflow_state: r.stage for r in wf_map.states}
	migrated = 0
	moved_names: list[str] = []

	def move(names, new_st):
		values = {new_field: new_st, **state_update_values(new_st)}
		values["anant_stage"] = stage_of.get(new_st) or STAGE_IN_PROGRESS
		for name in names:
			frappe.db.set_value("Task", name, values, update_modified=False)
		moved_names.extend(names)
		return len(names)

	read_field = old_field or new_field
	moves = dict(state_mapping)
	if read_field != new_field:
		# the new workflow keeps its state in another field: tasks in states both workflows have
		# keep their state (otherwise they would look empty and go back to the first state)
		for st in target_states:
			moves.setdefault(st, st)
	for old_st, new_st in moves.items():
		if old_st in target_states and read_field == new_field:
			continue
		names = frappe.get_all("Task", filters={**OPEN_TASK_FILTERS, read_field: old_st}, pluck="name")
		if names:
			migrated += move(names, new_st)
			if old_st != new_st:
				activity.log(
					None,
					"Setup",
					_("{0} open tasks moved from '{1}' to '{2}' when {3} was switched on.").format(len(names), old_st, new_st, workflow),
				)
	if target_states:
		empty = frappe.get_all("Task", filters={**OPEN_TASK_FILTERS, new_field: ["is", "not set"]}, pluck="name")
		if empty:
			migrated += move(empty, target_states[0])
			activity.log(
				None,
				"Setup",
				_("{0} open tasks with no workflow state were put in '{1}'.").format(len(empty), target_states[0]),
			)
	_reconcile_rounds(moved_names, wf_map, workflow)
	duties_proposed = wf_map.flags.get("duties_proposed") or levels.review_duty_proposals(wf_map)
	sync_kanban_board(workflow)
	from anant.services import backfill

	backfill.enqueue(force=True)
	return {
		"workflow": workflow,
		"status": wf_map.status,
		"duties_proposed": duties_proposed,
		"flaws": flaws,
		"migrated": migrated,
	}


def _reconcile_rounds(task_names: list[str], wf_map, workflow: str):
	"""Tasks moved by a workflow switch skip the Task save, so their review rounds are put in step
	here: a round left open on a task that is no longer in a review state is withdrawn, and a task
	moved into a review state gets its round."""
	from anant.services import activity, levels, reviews
	from anant.services.settings import feature_on

	if not task_names or not feature_on("enable_reviews"):
		return
	for name in set(task_names):
		task = frappe.get_doc("Task", name)
		row = state_row(task, wf_map)
		in_review = bool(row and row.open_review)
		rnd_name = reviews.open_round(name)
		if rnd_name and not in_review:
			rnd = frappe.get_doc("Anant Review Round", rnd_name)
			rnd.status = "Withdrawn"
			rnd.save(ignore_permissions=True)
			activity.log(
				task, "Review", _("Review round {0} withdrawn when {1} was switched on").format(rnd.round_no, workflow), reference=rnd
			)
		elif in_review and not rnd_name:
			reviews.on_enter_review_state(task)
			levels.on_state_change(task, None, None, row, wf_map)


KANBAN_BOARD = "Anant Stages"
_KANBAN_COLORS = {
	"blue": "Blue",
	"purple": "Purple",
	"green": "Green",
	"orange": "Orange",
	"red": "Red",
	"yellow": "Yellow",
	"cyan": "Cyan",
	"pink": "Pink",
}


def sync_kanban_board(workflow: str | None = None):
	"""Point the "Anant Stages" Kanban board at the workflow's own states (or ERPNext's Task status
	when no workflow is in use), with the states' colours. Cancelled states are archived. Written
	straight to the database: the board ships with the app, so Frappe only lets migrate save it."""
	if not frappe.db.exists("Kanban Board", KANBAN_BOARD):
		return
	workflow = workflow or active_workflow()
	if workflow:
		field = frappe.db.get_value("Workflow", workflow, "workflow_state_field") or "workflow_state"
		meta = states_meta(None, workflow)
	else:
		field = "status"
		meta = [m for m in states_meta(None, None) if m["name"] != "Changes needed"]
	board = frappe.get_doc("Kanban Board", KANBAN_BOARD)
	old = {c.column_name: c for c in board.columns}
	if board.field_name == field and [c.column_name for c in board.columns] == [m["name"] for m in meta]:
		return
	frappe.db.delete("Kanban Board Column", {"parent": KANBAN_BOARD, "parenttype": "Kanban Board"})
	for idx, m in enumerate(meta, start=1):
		col = frappe.get_doc(
			{
				"doctype": "Kanban Board Column",
				"parent": KANBAN_BOARD,
				"parenttype": "Kanban Board",
				"parentfield": "columns",
				"idx": idx,
				"column_name": m["name"],
				"status": "Archived" if m["is_cancelled"] else "Active",
				"indicator": _KANBAN_COLORS.get(m["color"], "Gray"),
				"order": old[m["name"]].order if m["name"] in old else None,
			}
		)
		col.db_insert()
	frappe.db.set_value("Kanban Board", KANBAN_BOARD, {"field_name": field, "modified": now_datetime()})
	frappe.clear_document_cache("Kanban Board", KANBAN_BOARD)


# Anant v1 migration helpers live in their own module; kept importable from here for older callers.
from anant.services.v1_workflow import _DROP, _V1_ROUND, translate_v1_condition  # noqa: E402
