"""The "Anant Stages" Kanban board: its columns follow the live workflow's states."""

import frappe
from frappe.utils import now_datetime

from anant.services.stage_map import active_workflow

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
		meta = _states_meta(None, workflow)
	else:
		field = "status"
		meta = [m for m in _states_meta(None, None) if m["name"] != "Changes needed"]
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


def _states_meta(company, workflow):
	from anant.services.workflows import states_meta

	return states_meta(company, workflow)
