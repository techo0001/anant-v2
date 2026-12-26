"""Bring tasks that existed before Anant into Anant.

tasks made before the app was installed have no Anant stage and no task team, so the
Anant screens (which list tasks by team member and by stage) would not show them. This works the
stage out from the workflow state or Task status and builds the team from Assigned To
list. It only reads standard data and only fills what is empty, so it is safe to run again.
"""

import json

import frappe
from frappe.utils import today

from anant.services import workflows

BATCH = 500


_NO_TEAM = """
	from `tabTask` t
	where t.is_template = 0 and ifnull(t._assign, '') not in ('', '[]')
	and not exists (
		select 1 from `tabAnant Task Member` m where m.parenttype = 'Task' and m.parent = t.name
	)"""

_NO_SHARE = """
	from `tabAnant Task Member` m
	where m.parenttype = 'Task' and ifnull(m.user, '') != ''
	and not exists (
		select 1 from `tabDocShare` s
		where s.share_doctype = 'Task' and s.share_name = m.parent and s.user = m.user
		and s.`read` = 1 and s.`write` = 1
	)"""


def pending_counts() -> dict:
	no_stage = frappe.db.count("Task", {"anant_stage": ["is", "not set"], "is_template": 0})
	no_team = frappe.db.sql(f"select count(*) {_NO_TEAM}")[0][0]
	no_baseline = (
		frappe.db.count(
			"Task",
			{
				"is_template": 0,
				"exp_end_date": ["is", "set"],
				"anant_original_end_date": ["is", "not set"],
			},
		)
		if frappe.get_meta("Task").has_field("anant_original_end_date")
		else 0
	)
	return {"no_stage": no_stage, "no_team": no_team, "no_baseline": no_baseline}


def missing_shares() -> int:
	return frappe.db.sql(f"select count(*) {_NO_SHARE}")[0][0]


def enqueue(force: bool = False):
	"""Run in a background job; quietly skip when there is nothing to do. Migrate passes no force,
	so a site with nothing missing starts no job (audit F-11); a map that goes live forces one,
	because every task's stage may change with it."""
	if not force:
		counts = pending_counts()
		if (
			not counts["no_stage"]
			and not counts["no_team"]
			and not counts.get("no_baseline")
			and not missing_shares()
		):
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
	has_baseline = frappe.get_meta("Task").has_field("anant_original_end_date")
	fields = ["name", "status", "company", "anant_stage", "_assign", "exp_end_date"]
	if has_baseline:
		fields.append("anant_original_end_date")
	if state_field:
		fields.append(state_field)
	maps = {}
	stages = teams = baselines = 0
	last = ""
	while True:
		# page by name, not by offset: each batch is an index range, however far in
		tasks = frappe.get_all(
			"Task",
			filters={"is_template": 0, "name": [">", last]},
			fields=fields,
			order_by="name asc",
			limit=BATCH,
		)
		if not tasks:
			break
		last = tasks[-1].name
		has_team = set(
			frappe.get_all(
				"Anant Task Member",
				filters={"parenttype": "Task", "parent": ["in", [t.name for t in tasks]]},
				pluck="parent",
				distinct=True,
			)
		)
		first_ext = {}
		if has_baseline and frappe.db.exists("DocType", "Anant Deadline Extension"):
			need_base = [t.name for t in tasks if t.exp_end_date and not t.get("anant_original_end_date")]
			if need_base:
				for ext in frappe.get_all(
					"Anant Deadline Extension",
					filters={"task": ["in", need_base], "status": "Approved"},
					fields=["task", "current_end_date"],
					order_by="creation asc",
				):
					if ext.task not in first_ext and ext.current_end_date:
						first_ext[ext.task] = ext.current_end_date
		for t in tasks:
			if t.company not in maps:
				maps[t.company] = workflows.get_map(t.company)
			stage = workflows.stage_for(t, maps[t.company])
			if stage != t.anant_stage:
				frappe.db.set_value("Task", t.name, "anant_stage", stage, update_modified=False)
				stages += 1
			if t.name not in has_team and _add_team(t):
				teams += 1
			if has_baseline and t.exp_end_date and not t.get("anant_original_end_date"):
				orig = first_ext.get(t.name) or t.exp_end_date
				frappe.db.set_value("Task", t.name, "anant_original_end_date", orig, update_modified=False)
				baselines += 1
		frappe.db.commit()  # nosemgrep: commit per batch so a large site is not one long transaction
	return {"stages": stages, "teams": teams, "baselines": baselines, "shares": ensure_shares()}


def ensure_shares() -> int:
	"""Every task team member can open and edit the task (teams written straight to the database,
	by this job or the v1 import, skip the share that a normal task save adds). Only the missing
	ones are read."""
	from anant.services.team import share_write

	missing = frappe.db.sql(f"select m.parent, m.user {_NO_SHARE}", as_dict=True)
	for m in missing:
		share_write(m.parent, m.user)
	frappe.db.commit()  # nosemgrep
	return len(missing)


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
