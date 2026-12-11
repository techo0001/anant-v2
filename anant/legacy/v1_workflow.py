"""Anant v1 to v2: workflow conditions that read Anant v1's own records.

Anant v1 kept its review levels in its own records and read them in workflow conditions. These
helpers rewrite such conditions for v2 (used when a working copy of a v1 workflow is made) and
repair older working copies. Nothing here runs for a workflow that never had v1 conditions.
"""

import frappe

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


def repair_v1_copy() -> str | None:
	"""If the task workflow in use is a working copy made before Anant kept review levels, and its
	original has v1 review conditions, make a new working copy that keeps the review levels, carry
	the stage map over and use it. Returns the new workflow's name, or None when nothing changed."""
	from anant.services import workflows

	active = workflows.active_workflow()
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
	if sig(current) == sig(workflows.copied_transitions(src)):
		return None
	new = workflows.working_copy(original)
	maps = frappe.get_all("Anant Workflow Map", filters={"workflow": active}, fields=["name", "company", "status"])
	for m in maps:
		rows = [r.as_dict() for r in frappe.get_doc("Anant Workflow Map", m.name).states]
		for r in rows:
			r["review_level"] = 0  # number the levels again for the copy
		workflows.save_map(new, rows, m.company, activate=m.status == "Active" and not m.company)
	if not maps:
		workflows.save_map(new, workflows.suggested_rows(new), None, activate=True)
	workflows.set_workflow_active(new)
	return new
