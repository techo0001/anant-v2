"""Bring Anant v1 records into Anant v2.

v1 kept its records in doctypes that were created in the database (not shipped in code) and in
custom fields on Task. This module reads those tables directly, so it works even after the v1 app
code is gone, and writes the matching v2 records:

    v1                                  v2
    Task.custom_anant_task_users        Task.anant_team (task team)
    Anant Safety Inspection Template    Quality Inspection Template (marked Safety for Anant)
    Quality Inspection Template (used)  the same template, marked Quality for Anant
    Anant Task Review Round             Anant Review Round
    Anant Task Quality Inspection       Anant Quality Inspection
    Anant Task Safety Inspection        Anant Safety Inspection (a current Safety Hold stops work)
    Anant EPS Timeline Extension        Anant Deadline Extension
    Task Exit Request                   Anant Handover (Leave this task)
    Task Collaboration Request          Anant Collaboration Request
    Anant Task Event, Task Exit Event   Anant Activity (history)

Open v1 items arrive open, so people carry on where they stopped. Finished items arrive with
their final result and serve as history. v1 records are never changed or deleted; a separate
step (lock_v1_records) can make them read-only once the import is checked.

Always run a dry run first: it reads everything, writes nothing and returns the same report.
Each imported record is noted in Anant Import Record, so the import can run again safely and
only picks up what is new.

From the command line:
    bench --site <site> execute anant.legacy.v1_import.run --kwargs "{'dry_run': 1}"
"""

import json

import frappe
from frappe.utils import cint, getdate, now_datetime, strip_html_tags

TABLES = {
	"team": "Anant Task User",
	"safety_template": "Anant Safety Inspection Template",
	"safety_template_item": "Anant Safety Template Check",
	"review": "Anant Task Review Round",
	"quality": "Anant Task Quality Inspection",
	"quality_reading": "Anant Task QC Reading",
	"safety": "Anant Task Safety Inspection",
	"safety_reading": "Anant Task Safety Reading",
	"extension": "Anant EPS Timeline Extension",
	"extension_decision": "Anant EPS Extension Decision",
	"exit": "Task Exit Request",
	"exit_event": "Task Exit Event",
	"collaboration": "Task Collaboration Request",
	"event": "Anant Task Event",
}

# v1 doctypes that lock_v1_records makes read-only
LOCKABLE = [
	TABLES[k]
	for k in ("safety_template", "review", "quality", "safety", "extension", "exit", "collaboration")
]

REVIEW_STATUS = {
	"Pending PE Review": "Waiting for review",
	"Pending PM Decision": "Recommended",
	"Pending PE Dispatch": "Approved",
	"Amendment Dispatched": "Sent back",
	"Approved": "Approved",
	"Rejected": "Sent back",
	"Cancelled": "Withdrawn",
}
PM_DECISION = {"Approve": "Approved", "Request Amendment": "Sent back", "Reject": "Sent back"}
PE_RECOMMENDATION = {"Recommend Approval": "Approve", "Recommend Amendment": "Changes needed"}
QUALITY_STATUS = {
	"Pending QC": "Open",
	"Approved": "Passed",
	"Rejected": "Failed",
	"Waived Off": "Waived",
	"Postponed": "Postponed",
}
SAFETY_STATUS = {
	"Pending Safety": "Open",
	"Cleared": "Passed",
	"Rejected": "Failed",
	"Waived Off": "Waived",
	"Postponed": "Postponed",
	"Safety Hold": "Failed",
}
READING_RESULT = {"Pass": "Pass", "Fail": "Fail", "Not Applicable": "Not applicable"}
EXTENSION_STATUS = {
	"Submitted": "Waiting for approval",
	"Approved": "Approved",
	"Rejected": "Rejected",
	"Cancelled": "Withdrawn",
}
EXIT_STATUS = {
	"Pending PM Review": "Waiting for approval",
	"Support Offered": "Waiting for approval",
	"Employee Confirmed Exit": "Waiting for approval",
	"Awaiting Handover": "Waiting for approval",
	"Handover Offered": "Waiting for new owner",
	"Declined": "Declined",
	"Continues": "Withdrawn",
	"Withdrawn": "Withdrawn",
	"Exit Completed": "Done",
}
HELP_STATUS = {
	"Pending PM Approval": "Waiting for approval",
	"Invited": "Waiting for answer",
	"Active": "Accepted",
	"Ended": "Accepted",
	"Declined": "Declined",
	"Rejected": "Declined",
}
JOINED_VIA = {"Handover": "Hand over", "Collaboration": "Collaboration"}


# ---------------------------------------------------------------- entry points


def run(dry_run: int | bool = 1) -> dict:
	"""Import (or with dry_run, only report). Returns the report and keeps a copy on the site."""
	importer = Importer(dry_run=bool(cint(dry_run)))
	report = importer.run()
	save_report(report)
	return report


def enqueue(dry_run: bool = True):
	frappe.enqueue(
		"anant.legacy.v1_import.run",
		queue="long",
		timeout=3600,
		job_id="anant_v1_import",
		deduplicate=True,
		dry_run=1 if dry_run else 0,
		now=frappe.flags.in_test,
	)


def has_v1_data() -> bool:
	return any(frappe.db.table_exists(t) for t in TABLES.values())


def save_report(report: dict):
	frappe.cache.set_value("anant_v1_import_report", report)
	if report.get("dry_run"):
		return  # a dry run writes nothing to the site
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": "anant-v1-import-{}{}.json".format(
				"dry-run-" if report["dry_run"] else "", now_datetime().strftime("%Y%m%d-%H%M%S")
			),
			"content": json.dumps(report, indent=1, default=str),
			"is_private": 1,
			"attached_to_doctype": "Anant Settings",
			"attached_to_name": "Anant Settings",
		}
	).insert(ignore_permissions=True)


def last_report() -> dict | None:
	report = frappe.cache.get_value("anant_v1_import_report")
	if report:
		return report
	name = frappe.db.get_value(
		"File",
		{"attached_to_doctype": "Anant Settings", "file_name": ["like", "anant-v1-import-%"]},
		"name",
		order_by="creation desc",
	)
	if not name:
		return None
	try:
		return json.loads(frappe.get_doc("File", name).get_content())
	except Exception:
		return None


def lock_v1_records() -> list[str]:
	"""Make the v1 doctypes read-only for everyone (read and report stay on)."""
	locked = []
	for doctype in LOCKABLE:
		if not frappe.db.exists("DocType", doctype):
			continue
		for perm_doctype in ("DocPerm", "Custom DocPerm"):
			frappe.db.sql(
				f"""update `tab{perm_doctype}` set `write`=0, `create`=0, `delete`=0, `submit`=0,
				`cancel`=0, `amend`=0, `import`=0 where parent=%s""",  # nosec: fixed table names
				doctype,
			)
		frappe.db.set_value("DocType", doctype, "in_create", 1, update_modified=False)
		frappe.clear_cache(doctype=doctype)
		locked.append(doctype)
	return locked


# ---------------------------------------------------------------- the importer


class Importer:
	def __init__(self, dry_run: bool = True):
		self.dry_run = dry_run
		self.report = {
			"dry_run": dry_run,
			"started": str(now_datetime()),
			"sections": {},
			"attention": [],
		}
		self.done = {}
		for r in frappe.get_all(
			"Anant Import Record", fields=["source_doctype", "source_name", "target_name"]
		):
			self.done[(r.source_doctype, r.source_name)] = r.target_name
		self.tasks = {
			t.name: t
			for t in frappe.get_all(
				"Task", fields=["name", "subject", "project", "company", "status", "exp_end_date"]
			)
		}
		self.users = set(frappe.get_all("User", pluck="name"))
		self.planned_names = {}  # (source_doctype, source_name) -> name the record would get

	# ---- helpers

	def section(self, key: str, label: str) -> dict:
		return self.report["sections"].setdefault(
			key, {"label": label, "found": 0, "new": 0, "already": 0, "skipped": 0, "open": 0, "notes": []}
		)

	def note(self, sec: dict, text: str):
		if len(sec["notes"]) < 50:
			sec["notes"].append(text)

	def attention(self, text: str):
		if len(self.report["attention"]) < 200:
			self.report["attention"].append(text)

	def rows(self, key: str, order: str = "creation asc") -> list[dict]:
		table = TABLES[key]
		if not frappe.db.table_exists(table):
			return []
		return frappe.db.sql(f"select * from `tab{table}` order by {order}", as_dict=True)  # nosec

	def children(self, key: str) -> dict[str, list[dict]]:
		out = {}
		for row in self.rows(key, "parent asc, idx asc"):
			out.setdefault(row.parent, []).append(row)
		return out

	def user(self, value):
		return value if value and value in self.users else None

	def target(self, source_doctype, source_name):
		return self.done.get((source_doctype, source_name)) or self.planned_names.get(
			(source_doctype, source_name)
		)

	def save(self, doc, source_doctype: str, source_name: str):
		"""Insert without Anant's own rules (the v1 record already went through v1's) and note it."""
		if self.dry_run:
			self.planned_names[(source_doctype, source_name)] = f"(new {doc.doctype})"
			return doc
		doc.flags.ignore_validate = True
		doc.flags.ignore_links = True
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_permissions = True
		doc.insert()
		frappe.get_doc(
			{
				"doctype": "Anant Import Record",
				"source_doctype": source_doctype,
				"source_name": source_name,
				"target_doctype": doc.doctype,
				"target_name": doc.name,
			}
		).insert(ignore_permissions=True)
		self.done[(source_doctype, source_name)] = doc.name
		return doc

	def base(self, row) -> dict:
		task = self.tasks.get(row.get("task"))
		return {
			"task": row.get("task"),
			"task_subject": task.subject if task else None,
			"project": row.get("project") or (task.project if task else None),
			"company": row.get("company") or (task.company if task else None),
		}

	def known_task(self, sec, row, source) -> bool:
		if row.get("task") in self.tasks:
			return True
		sec["skipped"] += 1
		self.note(sec, f"{source} {row.name}: task {row.get('task') or '(none)'} not found, skipped")
		return False

	def seen(self, sec, source, name) -> bool:
		sec["found"] += 1
		if (source, name) in self.done:
			sec["already"] += 1
			return True
		return False

	# ---- run

	def run(self) -> dict:
		if not has_v1_data():
			self.report["message"] = "No Anant v1 tables were found on this site. Nothing to import."
			return self.report
		frappe.flags.in_import = True
		frappe.flags.anant_internal_import = True  # Task events skip logs, alerts and gates
		try:
			self.templates()
			self.teams()
			self.reviews()
			self.checks("quality")
			self.checks("safety")
			self.planned_checks()
			self.extensions()
			self.exits()
			self.collaboration()
			self.history()
		finally:
			frappe.flags.in_import = False
			frappe.flags.anant_internal_import = False
		if not self.dry_run:
			from anant.services import backfill
			from anant.services.team import backfill_share_from

			self.report["stages_and_teams"] = backfill.run()
			self.report["share_givers"] = backfill_share_from()
		self.report["finished"] = str(now_datetime())
		return self.report

	# ---- check templates

	def templates(self):
		sec = self.section("templates", "Check templates")
		items = self.children("safety_template_item")
		for row in self.rows("safety_template"):
			if self.seen(sec, TABLES["safety_template"], row.name):
				continue
			points = [
				{
					"check_point": i.parameter,
					"answer_type": "Reading" if i.numeric else "Safe or not safe",
					"expected_value": _short(i.requirement),
					"min_value": i.min_value if i.numeric else None,
					"max_value": i.max_value if i.numeric else None,
					"required": 1,
				}
				for i in items.get(row.name, [])
				if i.parameter
			]
			self.save_template(
				sec,
				TABLES["safety_template"],
				row.name,
				row.template_name or row.name,
				"Safety",
				points,
				row.description,
				cint(row.is_active),
			)
		used = {r.inspection_template for r in self.rows("quality") if r.get("inspection_template")}
		if frappe.db.table_exists("Task") and frappe.db.has_column("Task", "custom_anant_qc_template"):
			used |= set(
				frappe.get_all(
					"Task",
					filters={"custom_anant_qc_template": ["is", "set"]},
					pluck="custom_anant_qc_template",
					distinct=True,
				)
			)
		for name in sorted(used):
			if not frappe.db.exists("Quality Inspection Template", name):
				continue
			if self.seen(sec, "Quality Inspection Template", name):
				continue
			erp = frappe.get_doc("Quality Inspection Template", name)
			points = [
				{
					"check_point": p.specification,
					"answer_type": "Reading" if p.numeric else "Yes or no",
					"expected_value": _short(p.value or p.get("acceptance_formula")),
					"min_value": p.min_value if p.numeric else None,
					"max_value": p.max_value if p.numeric else None,
					"required": 1,
				}
				for p in erp.item_quality_inspection_parameter
				if p.specification
			]
			self.save_template(sec, "Quality Inspection Template", name, name, "Quality", points, None, 1)

	def save_template(self, sec, source, source_name, title, check_type, points, description, enabled):
		from anant.services import templates

		if source == templates.TEMPLATE:
			# v1 already used this standard template for quality checks: mark it for Anant
			if templates.kind_of_template(source_name):
				sec["already"] += 1
				self.done[(source, source_name)] = source_name
				return
			if not self.dry_run:
				frappe.db.set_value(templates.TEMPLATE, source_name, templates.KIND_FIELD, check_type)
				self.done[(source, source_name)] = source_name
			self.planned_names[(source, source_name)] = source_name
			sec["new"] += 1
			return
		name = title
		existing = templates.kind_of_template(name) if frappe.db.exists(templates.TEMPLATE, name) else None
		if frappe.db.exists(templates.TEMPLATE, name) and existing != check_type:
			name = f"{title} ({check_type})"
			existing = templates.kind_of_template(name)
		if existing:
			sec["already"] += 1
			if not self.dry_run:
				frappe.get_doc(
					{
						"doctype": "Anant Import Record",
						"source_doctype": source,
						"source_name": source_name,
						"target_doctype": templates.TEMPLATE,
						"target_name": name,
					}
				).insert(ignore_permissions=True)
			self.done[(source, source_name)] = name
			return
		if not points:
			self.note(sec, f"{check_type} template {title} has no check points")
		doc = templates.make_template(name, check_type, points, description, enabled, insert=False)
		self.save(doc, source, source_name)
		self.planned_names[(source, source_name)] = name
		sec["new"] += 1

	# ---- task teams

	def teams(self):
		sec = self.section("teams", "Task users")
		rows = [r for r in self.rows("team", "parent asc, idx asc") if r.get("parenttype") == "Task"]
		by_task = {}
		for r in rows:
			by_task.setdefault(r.parent, []).append(r)
		has_team = set(
			frappe.get_all("Anant Task Member", filters={"parenttype": "Task"}, pluck="parent", distinct=True)
		)
		for task, members in by_task.items():
			sec["found"] += 1
			if task not in self.tasks:
				sec["skipped"] += 1
				continue
			if task in has_team:
				sec["already"] += 1
				continue
			people = []
			for m in members:
				user = self.user(m.user)
				if user and user not in [p[0] for p in people]:
					people.append((user, m))
			if not people:
				sec["skipped"] += 1
				self.note(sec, f"Task {task}: no v1 team member is a user on this site")
				continue
			owners = [p for p in people if p[1].get("task_role") == "Task Owner"]
			owner = owners[0][0] if owners else people[0][0]
			if len(owners) != 1:
				self.note(sec, f"Task {task}: {len(owners)} owners in v1, {owner} is the owner now")
			sec["new"] += 1
			if self.dry_run:
				continue
			ordered = [p for p in people if p[0] == owner] + [p for p in people if p[0] != owner]
			for idx, (user, m) in enumerate(ordered, 1):
				frappe.get_doc(
					{
						"doctype": "Anant Task Member",
						"parent": task,
						"parenttype": "Task",
						"parentfield": "anant_team",
						"idx": idx,
						"user": user,
						"full_name": frappe.utils.get_fullname(user),
						"member_role": "Owner" if user == owner else "Contributor",
						"share": 100 if user == owner else 0,
						"joined_on": getdate(m.creation) if m.get("creation") else getdate(),
						"joined_via": JOINED_VIA.get(m.get("source"), "Assigned"),
					}
				).db_insert()

	# ---- reviews

	def reviews(self):
		sec = self.section("reviews", "Review rounds")
		source = TABLES["review"]
		for row in self.rows("review", "task asc, round_no asc, creation asc"):
			if self.seen(sec, source, row.name) or not self.known_task(sec, row, "Review round"):
				continue
			round_no = cint(row.round_no) or 1
			while (
				frappe.db.exists("Anant Review Round", f"{row.task}-R{round_no}")
				or ("Anant Review Round", f"{row.task}-R{round_no}") in self.planned_names
			):
				round_no += 1
			self.planned_names[("Anant Review Round", f"{row.task}-R{round_no}")] = True
			status = REVIEW_STATUS.get(row.review_status, "Waiting for review")
			decision = PM_DECISION.get(row.get("pm_decision"))
			if status == "Recommended" and not row.get("pe_recommendation"):
				status = "Waiting for review"
			notes = "\n\n".join(
				x for x in (_text(row.get("pm_directive")), _text(row.get("final_owner_instructions"))) if x
			)
			doc = frappe.get_doc(
				{
					"doctype": "Anant Review Round",
					**self.base(row),
					"round_no": round_no,
					"status": status,
					"submitted_by": self.user(row.get("submitted_by")),
					"submitted_on": row.get("submitted_at"),
					"submission_notes": _text(row.get("submission_evidence")),
					"reviewer": self.user(row.get("reviewed_by_pe") or row.get("designated_pe")),
					"recommendation": PE_RECOMMENDATION.get(row.get("pe_recommendation")),
					"recommended_on": row.get("pe_reviewed_at"),
					"reviewer_notes": _text(row.get("pe_remarks")),
					"decided_by": self.user(row.get("pm_user")) if decision else None,
					"decision": decision if status in ("Approved", "Sent back") else None,
					"decided_on": row.get("pm_decided_at"),
					"decision_notes": notes or None,
				}
			)
			if status in ("Waiting for review", "Recommended"):
				sec["open"] += 1
			if row.review_status == "Pending PE Dispatch":
				self.attention(
					f"Review on task {row.task} was approved in v1 but not yet sent to the owner. "
					"It comes in as approved; move the task on if it has not moved."
				)
			self.save(doc, source, row.name)
			sec["new"] += 1
		if not self.dry_run:
			self.sync_round_numbers()

	def sync_round_numbers(self):
		"""Each task's round counter follows the highest imported round, so the next submission in
		v2 opens round N+1 instead of colliding with an imported {task}-R1."""
		for row in frappe.get_all(
			"Anant Review Round",
			fields=["task", {"MAX": "round_no", "as": "top"}],
			group_by="task",
		):
			if row.task and cint(frappe.db.get_value("Task", row.task, "anant_review_round")) < cint(row.top):
				frappe.db.set_value("Task", row.task, "anant_review_round", cint(row.top), update_modified=False)

	# ---- quality and safety checks

	def checks(self, kind: str):
		is_safety = kind == "safety"
		sec = self.section(kind, "Safety checks" if is_safety else "Quality checks")
		source = TABLES[kind]
		doctype = "Anant Safety Inspection" if is_safety else "Anant Quality Inspection"
		statuses = SAFETY_STATUS if is_safety else QUALITY_STATUS
		readings = self.children(f"{kind}_reading")
		rows = self.rows(kind, "task asc, inspection_round asc, creation asc")
		superseded = {r.previous_inspection for r in rows if r.get("previous_inspection")}
		latest = {}
		for r in rows:
			latest[r.task] = r.name
		template_source = TABLES["safety_template"] if is_safety else "Quality Inspection Template"
		for row in rows:
			if self.seen(sec, source, row.name) or not self.known_task(sec, row, kind.title() + " check"):
				continue
			status = statuses.get(row.inspection_status, "Open")
			if status == "Failed" and row.name in superseded:
				status = "Re-inspected"
			if row.inspection_status == "Waived Off":
				self.note(sec, f"{row.name} was waived off in v1, imported as cancelled")
			doc = frappe.get_doc(
				{
					"doctype": doctype,
					**self.base(row),
					"template": self.target(template_source, row.get("inspection_template")),
					"status": status,
					"inspector": self.user(row.get("inspector")),
					"due_date": row.get("followup_on"),
					"recheck_of": self.target(source, row.get("previous_inspection")),
					"checked_on": row.get("decided_on"),
					"notes": "\n\n".join(
						x
						for x in (
							_text(row.get("inspection_notes")),
							_text(row.get("decision_note")),
							_text(row.get("correction_summary")),
						)
						if x
					)
					or None,
					"readings": [
						_reading(r, is_safety, create=not self.dry_run) for r in readings.get(row.name, []) if r.parameter
					],
				}
			)
			if is_safety and row.inspection_status == "Safety Hold" and latest.get(row.task) == row.name:
				doc.update(
					{
						"stop_work": 1,
						"stop_work_reason": _text(row.get("decision_note")) or "Safety hold from v1",
						"stopped_by": self.user(row.get("decided_by")),
						"stopped_on": row.get("decided_on"),
					}
				)
				self.attention(f"Work on task {row.task} stays stopped: safety hold {row.name} from v1.")
			if status == "Open":
				sec["open"] += 1
				if not doc.inspector:
					self.attention(f"{kind.title()} check {row.name} on task {row.task} has no inspector.")
			self.save(doc, source, row.name)
			sec["new"] += 1

	def planned_checks(self):
		"""Open tasks that v1 marked as needing a check, with a template but no inspection yet."""
		sec = self.section("planned", "Checks planned on open tasks")
		meta = frappe.get_meta("Task")
		for kind, req, tpl, src, doctype in (
			(
				"quality",
				"custom_anant_qc_required",
				"custom_anant_qc_template",
				"Quality Inspection Template",
				"Anant Quality Inspection",
			),
			(
				"safety",
				"custom_anant_safety_required",
				"custom_anant_safety_template",
				TABLES["safety_template"],
				"Anant Safety Inspection",
			),
		):
			if not (meta.has_field(req) and meta.has_field(tpl)):
				continue
			inspected = {r.task for r in self.rows(kind)}
			for t in frappe.get_all(
				"Task",
				filters={
					req: 1,
					tpl: ["is", "set"],
					"status": ["not in", ["Completed", "Cancelled", "Template"]],
				},
				fields=["name", tpl],
			):
				key = (f"Task {kind} plan", t.name)
				sec["found"] += 1
				if key in self.done:
					sec["already"] += 1
					continue
				if t.name in inspected:
					sec["skipped"] += 1
					continue
				template = self.target(src, t.get(tpl))
				if not template:
					sec["skipped"] += 1
					self.note(sec, f"Task {t.name}: template {t.get(tpl)} not found")
					continue
				t["task"] = t.name
				doc = frappe.get_doc(
					{"doctype": doctype, **self.base(t), "template": template, "status": "Planned"}
				)
				self.save(doc, *key)
				if not self.dry_run:
					frappe.db.set_value("Task", t.name, "anant_checks_required", 1, update_modified=False)
				sec["new"] += 1

	# ---- deadline extensions

	def extensions(self):
		sec = self.section("extensions", "Deadline extensions")
		source = TABLES["extension"]
		decisions = self.children("extension_decision")
		for row in self.rows("extension"):
			if self.seen(sec, source, row.name) or not self.known_task(sec, row, "Extension"):
				continue
			if row.approval_status == "Draft" or row.approval_status not in EXTENSION_STATUS:
				sec["skipped"] += 1
				self.note(sec, f"{row.name}: {row.approval_status or 'no status'} in v1, not imported")
				continue
			status = EXTENSION_STATUS[row.approval_status]
			steps = [
				{
					"step_no": cint(d.step_no) or idx,
					"label": d.approver_role or "Approver",
					"approver_type": "Role" if d.approver_role else "Project manager",
					"approver_role": d.approver_role,
					"decision": d.decision,
					"decided_by": self.user(d.decided_by),
					"decided_on": d.decided_on,
					"notes": _text(d.decision_note),
				}
				for idx, d in enumerate(decisions.get(row.name, []), 1)
			]
			current_step = len(steps) or 1
			if status == "Waiting for approval":
				current_step = len(steps) + 1
				steps.append(
					{"step_no": current_step, "label": "Project manager", "approver_type": "Project manager"}
				)
				sec["open"] += 1
			reason = " - ".join(x for x in (row.get("reason_category"), _text(row.get("description"))) if x)
			doc = frappe.get_doc(
				{
					"doctype": "Anant Deadline Extension",
					**self.base(row),
					"status": status,
					"requested_by": self.user(row.get("requester")),
					"current_step": current_step,
					"current_end_date": row.get("current_operational_due_before")
					or row.get("original_baseline_end"),
					"new_end_date": row.get("proposed_operational_due"),
					"extra_days": cint(row.get("requested_days")),
					"reason": reason or "Imported from v1",
					"evidence": row.get("evidence"),
					"approval_steps": steps,
				}
			)
			self.save(doc, source, row.name)
			sec["new"] += 1

	# ---- leaving a task

	def exits(self):
		sec = self.section("handovers", "Leave and hand over requests")
		source = TABLES["exit"]
		for row in self.rows("exit"):
			if self.seen(sec, source, row.name) or not self.known_task(sec, row, "Exit request"):
				continue
			status = EXIT_STATUS.get(row.status, "Withdrawn")
			to_user = self.user(row.get("handover_to"))
			notes = [_text(row.get("pm_remarks"))]
			if row.status == "Awaiting Handover":
				notes.append("v1: exit approved, waiting for the project manager to pick who takes over.")
				self.attention(f"Task {row.task}: {row.employee} is leaving; pick who takes over.")
			if row.status == "Support Offered":
				notes.append("v1: the project manager offered support instead.")
			if status == "Waiting for new owner" and not to_user:
				status = "Waiting for approval"
			if status in ("Waiting for approval", "Waiting for new owner"):
				sec["open"] += 1
			doc = frappe.get_doc(
				{
					"doctype": "Anant Handover",
					**self.base(row),
					"handover_type": "Leave this task",
					"status": status,
					"from_user": self.user(row.get("employee")),
					"to_user": to_user,
					"reason": " - ".join(
						x for x in (row.get("reason_category"), _text(row.get("reason_details"))) if x
					)
					or "Imported from v1",
					"checklist": [{"item": _text(row.get("handover_note")), "done": 1}]
					if row.get("handover_note")
					else [],
					"accepted_on": row.get("handover_accepted_on"),
					"decided_by": self.user(row.get("pm_decided_by")),
					"decided_on": row.get("pm_action_on"),
					"response_notes": "\n".join(n for n in notes if n) or None,
				}
			)
			self.save(doc, source, row.name)
			sec["new"] += 1

	# ---- asking for help

	def collaboration(self):
		sec = self.section("help", "Collaboration requests")
		source = TABLES["collaboration"]
		for row in self.rows("collaboration"):
			if self.seen(sec, source, row.name) or not self.known_task(sec, row, "Collaboration"):
				continue
			status = HELP_STATUS.get(row.status, "Withdrawn")
			if status == "Waiting for answer":
				sec["open"] += 1
			doc = frappe.get_doc(
				{
					"doctype": "Anant Collaboration Request",
					**self.base(row),
					"status": status,
					"requested_by": self.user(row.get("requested_by")),
					"ask_user": self.user(row.get("invited_user")),
					"share_offered": 0,
					"reason": _text(row.get("note")) or "Imported from v1",
					"response_notes": _text(row.get("pm_note")),
				}
			)
			self.save(doc, source, row.name)
			sec["new"] += 1

	# ---- history

	def history(self):
		sec = self.section("history", "History (activity log)")
		existing = set(
			frappe.get_all(
				"Anant Activity",
				filters={"reference_doctype": ["in", [TABLES["event"], TABLES["exit_event"]]]},
				pluck="reference_name",
			)
		)
		values = []
		for key, kind in (("event", None), ("exit_event", "Leave task")):
			for row in self.rows(key):
				sec["found"] += 1
				if row.name in existing:
					sec["already"] += 1
					continue
				task = self.tasks.get(row.get("task"))
				if not task:
					sec["skipped"] += 1
					continue
				event = row.get("event_type") or ""
				before = row.get("previous_state") or row.get("from_status")
				after = row.get("current_state") or row.get("to_status")
				summary = "v1: " + " ".join(
					x
					for x in (
						event,
						f"{before} to {after}" if before or after else "",
						_text(row.get("details")),
					)
					if x
				)
				values.append(
					(
						frappe.generate_hash(length=10),
						row.get("task"),
						task.project,
						task.company,
						kind or _activity_type(event),
						self.user(row.get("actor")),
						row.get("occurred_at") or row.get("event_time") or row.creation,
						after if kind is None else None,
						TABLES[key],
						row.name,
						summary[:1000],
						row.creation,
						row.creation,
						"Administrator",
						"Administrator",
					)
				)
				sec["new"] += 1
		if values and not self.dry_run:
			fields = (
				"name",
				"task",
				"project",
				"company",
				"activity_type",
				"user",
				"on",
				"workflow_state",
				"reference_doctype",
				"reference_name",
				"summary",
				"creation",
				"modified",
				"owner",
				"modified_by",
			)
			frappe.db.bulk_insert("Anant Activity", fields, values, chunk_size=500)


# ---------------------------------------------------------------- small helpers


def _text(value) -> str | None:
	if not value:
		return None
	text = strip_html_tags(str(value)).strip()
	return text or None


def _short(value, limit: int = 140) -> str | None:
	text = _text(value)
	return text[:limit] if text else None


def _reading(r, is_safety: bool, create: bool = True) -> dict:
	"""A v1 reading as a Quality Inspection Reading row."""
	from anant.services import templates

	return templates.reading_from_answer(
		{
			"check_point": r.parameter,
			"answer_type": "Reading" if r.numeric else ("Safe or not safe" if is_safety else "Yes or no"),
			"expected_value": _short(r.requirement),
			"min_value": r.min_value if r.numeric else None,
			"max_value": r.max_value if r.numeric else None,
			"required": 1,
		},
		_short(r.observed_value),
		READING_RESULT.get(r.result, ""),
		create=create,
		anant_severity=("Critical" if r.get("critical_control") else "Medium")
		if is_safety and r.result == "Fail"
		else None,
		anant_photo=r.get("evidence"),
		anant_remarks=_text(r.get("remarks")),
	)


def _activity_type(event: str) -> str:
	e = (event or "").lower()
	for words, kind in (
		(("safety", "hold"), "Safety inspection"),
		(("qc", "quality", "inspection"), "Quality inspection"),
		(("review", "amend", "dispatch", "approv"), "Review"),
		(("extension", "timeline", "deadline"), "Deadline extension"),
		(("handover", "hand over", "nominat"), "Hand over"),
		(("exit", "leave"), "Leave task"),
		(("collab", "help", "invite"), "Collaboration"),
		(("owner", "co-owner", "member", "user", "assign"), "Team change"),
	):
		if any(w in e for w in words):
			return kind
	return "Stage change"
