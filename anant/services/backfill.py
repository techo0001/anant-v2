"""Bring tasks that existed before Anant into Anant.

ERPNext tasks made before the app was installed have no Anant stage and no task team, so the
Anant screens (which list tasks by team member and by stage) would not show them. This works the
stage out from the workflow state or Task status and builds the team from ERPNext's Assigned To
list. It only reads standard ERPNext data and only fills what is empty, so it is safe to run again.
"""

import json

import frappe
from frappe.utils import today

from anant.services import workflows

BATCH = 500


def pending_counts() -> dict:
	no_stage = frappe.db.count("Task", {"anant_stage": ["is", "not set"], "is_template": 0})
	with_team = frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task"}, pluck="parent", distinct=True
	)
	no_team = frappe.db.count(
		"Task",
		{
			"is_template": 0,
			"_assign": ["not in", ["", "[]"]],
			**({"name": ["not in", with_team]} if with_team else {}),
		},
	)
	return {"no_stage": no_stage, "no_team": no_team}


def enqueue(force: bool = False):
	"""Run in a background job; quietly skip when there is nothing to do."""
	if not force:
		counts = pending_counts()
		if not counts["no_stage"] and not counts["no_team"]:
			return
	frappe.enqueue(
		"anant.services.backfill.run",
		queue="long",
		job_id="anant_bring_in_tasks",
		deduplicate=True,
		enqueue_after_commit=True,
		now=frappe.flags.in_test,
	)


def run() -> dict:
	state_field = workflows.state_field()
	fields = ["name", "status", "company", "anant_stage", "_assign"]
	if state_field:
		fields.append(state_field)
	maps = {}
	has_team = set(
		frappe.get_all("Anant Task Member", filters={"parenttype": "Task"}, pluck="parent", distinct=True)
	)
	stages = teams = 0
	start = 0
	while True:
		tasks = frappe.get_all(
			"Task",
			filters={"is_template": 0},
			fields=fields,
			order_by="creation asc",
			limit_start=start,
			limit_page_length=BATCH,
		)
		if not tasks:
			break
		start += BATCH
		for t in tasks:
			if t.company not in maps:
				maps[t.company] = workflows.get_map(t.company)
			stage = workflows.stage_for(t, maps[t.company])
			if stage != t.anant_stage:
				frappe.db.set_value("Task", t.name, "anant_stage", stage, update_modified=False)
				stages += 1
			if t.name not in has_team and _add_team(t):
				teams += 1
		frappe.db.commit()  # nosemgrep: commit per batch so a large site is not one long transaction
	return {"stages": stages, "teams": teams, "shares": ensure_shares()}


def ensure_shares() -> int:
	"""Every task team member can open and edit the task (teams written straight to the database,
	by this job or the v1 import, skip the share that a normal task save adds)."""
	from anant.services.team import share_write

	members = frappe.get_all(
		"Anant Task Member", filters={"parenttype": "Task"}, fields=["parent", "user"], limit=0
	)
	shared = {
		(r.share_name, r.user)
		for r in frappe.get_all(
			"DocShare",
			filters={"share_doctype": "Task", "read": 1, "write": 1},
			fields=["share_name", "user"],
			limit=0,
		)
	}
	added = 0
	for m in members:
		if m.user and (m.parent, m.user) not in shared:
			share_write(m.parent, m.user)
			added += 1
	frappe.db.commit()  # nosemgrep
	return added


def _add_team(task) -> bool:
	try:
		assigned = [u for u in json.loads(task._assign or "[]") if u]
	except ValueError:
		return False
	assigned = [u for u in dict.fromkeys(assigned) if frappe.db.exists("User", u)]
	if not assigned:
		return False
	for idx, user in enumerate(assigned):
		row = frappe.get_doc(
			{
				"doctype": "Anant Task Member",
				"parent": task.name,
				"parenttype": "Task",
				"parentfield": "anant_team",
				"idx": idx + 1,
				"user": user,
				"full_name": frappe.db.get_value("User", user, "full_name"),
				"member_role": "Owner" if idx == 0 else "Contributor",
				"share": 100 if idx == 0 else 0,
				"joined_on": today(),
				"joined_via": "Assigned",
			}
		)
		row.db_insert()
	return True
