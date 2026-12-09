"""v1 import: builds small v1-shaped tables (as v1 kept them in the database) and imports them."""

import frappe
from frappe.utils import add_days, now_datetime, today

from anant.services import reviews, v1_import
from anant.tests.test_anant import AnantTestCase, u

INT, TXT, DT, DATE, FLT = "int", "longtext", "datetime(6)", "date", "decimal(21,9)"
V1 = {
	"Anant Task User": {"user": TXT, "task_role": TXT, "source": TXT},
	"Anant Safety Inspection Template": {"template_name": TXT, "is_active": INT, "description": TXT},
	"Anant Safety Template Check": {
		"parameter": TXT,
		"numeric": INT,
		"min_value": FLT,
		"max_value": FLT,
		"requirement": TXT,
	},
	"Anant Task Review Round": {
		"task": TXT,
		"round_no": INT,
		"review_status": TXT,
		"submitted_by": TXT,
		"submitted_at": DT,
		"submission_evidence": TXT,
		"designated_pe": TXT,
		"pe_recommendation": TXT,
		"pm_user": TXT,
		"pm_decision": TXT,
		"pm_directive": TXT,
	},
	"Anant Task Safety Inspection": {
		"task": TXT,
		"inspection_template": TXT,
		"inspector": TXT,
		"inspection_status": TXT,
		"inspection_round": INT,
		"previous_inspection": TXT,
		"decision_note": TXT,
		"decided_by": TXT,
		"decided_on": DT,
	},
	"Anant Task Safety Reading": {
		"parameter": TXT,
		"numeric": INT,
		"observed_value": TXT,
		"result": TXT,
		"critical_control": INT,
	},
	"Anant EPS Timeline Extension": {
		"task": TXT,
		"requester": TXT,
		"approval_status": TXT,
		"proposed_operational_due": DATE,
		"requested_days": INT,
		"description": TXT,
	},
	"Task Exit Request": {"task": TXT, "employee": TXT, "status": TXT, "handover_to": TXT},
	"Task Collaboration Request": {
		"task": TXT,
		"requested_by": TXT,
		"invited_user": TXT,
		"status": TXT,
		"note": TXT,
	},
	"Anant Task Event": {
		"task": TXT,
		"event_type": TXT,
		"previous_state": TXT,
		"current_state": TXT,
		"actor": TXT,
		"occurred_at": DT,
	},
}


def make_tables():
	for table, cols in V1.items():
		extra = ", ".join(f"`{c}` {t}" for c, t in cols.items())
		frappe.db.sql_ddl(
			f"""create table if not exists `tab{table}` (name varchar(140) primary key,
			creation datetime(6), modified datetime(6), owner varchar(140), docstatus int default 0,
			parent varchar(140), parenttype varchar(140), parentfield varchar(140), idx int, {extra})"""
		)


def drop_tables():
	for table in V1:
		frappe.db.sql_ddl(f"drop table if exists `tab{table}`")


def put(table, **values):
	values.setdefault("name", frappe.generate_hash(length=10))
	values.setdefault("creation", now_datetime())
	cols = ", ".join(f"`{k}`" for k in values)
	frappe.db.sql(
		f"insert into `tab{table}` ({cols}) values ({', '.join(['%s'] * len(values))})", list(values.values())
	)
	return values["name"]


class TestV1Import(AnantTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_tables()

	@classmethod
	def tearDownClass(cls):
		drop_tables()
		super().tearDownClass()

	def seed(self):
		frappe.set_user("Administrator")
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": "v1 task",
				"status": "Working",
				"exp_end_date": add_days(today(), 3),
			}
		).insert()
		frappe.db.delete("Anant Task Member", {"parent": task.name})
		put(
			"Anant Task User",
			parent=task.name,
			parenttype="Task",
			parentfield="custom_anant_task_users",
			idx=1,
			user=u("helper"),
			task_role="Co-Owner",
			source="Collaboration",
		)
		put(
			"Anant Task User",
			parent=task.name,
			parenttype="Task",
			parentfield="custom_anant_task_users",
			idx=2,
			user=u("owner"),
			task_role="Task Owner",
			source="PM Direct",
		)
		tpl = f"Scaffold {frappe.generate_hash(length=4)}"
		put("Anant Safety Inspection Template", name=tpl, template_name=tpl, is_active=1)
		put(
			"Anant Safety Template Check",
			parent=tpl,
			parenttype="Anant Safety Inspection Template",
			parentfield="checks",
			idx=1,
			parameter="Guard rails fixed",
			numeric=0,
			requirement="<b>All</b> sides",
		)
		put(
			"Anant Task Review Round",
			task=task.name,
			round_no=1,
			review_status="Amendment Dispatched",
			submitted_by=u("owner"),
			submission_evidence="<p>photos</p>",
			designated_pe=u("reviewer"),
			pe_recommendation="Recommend Amendment",
			pm_user=u("pm"),
			pm_decision="Request Amendment",
			pm_directive="Fix the joints",
		)
		put(
			"Anant Task Review Round",
			task=task.name,
			round_no=2,
			review_status="Pending PE Review",
			submitted_by=u("owner"),
		)
		first = put(
			"Anant Task Safety Inspection",
			task=task.name,
			inspection_template=tpl,
			inspector=u("so"),
			inspection_status="Rejected",
			inspection_round=1,
		)
		hold = put(
			"Anant Task Safety Inspection",
			task=task.name,
			inspection_template=tpl,
			inspector=u("so"),
			inspection_status="Safety Hold",
			inspection_round=2,
			previous_inspection=first,
			decision_note="No harness",
			decided_by=u("so"),
		)
		put(
			"Anant Task Safety Reading",
			parent=hold,
			parenttype="Anant Task Safety Inspection",
			parentfield="readings",
			idx=1,
			parameter="Harness worn",
			numeric=0,
			result="Fail",
			critical_control=1,
		)
		put(
			"Anant EPS Timeline Extension",
			task=task.name,
			requester=u("owner"),
			approval_status="Submitted",
			proposed_operational_due=add_days(today(), 10),
			requested_days=7,
			description="Rain",
		)
		put("Anant EPS Timeline Extension", task=task.name, requester=u("owner"), approval_status="Draft")
		put(
			"Task Exit Request",
			task=task.name,
			employee=u("helper"),
			status="Handover Offered",
			handover_to=u("pm"),
		)
		put(
			"Task Collaboration Request",
			task=task.name,
			requested_by=u("owner"),
			invited_user=u("helper"),
			status="Active",
			note="Need a hand",
		)
		put(
			"Anant Task Event",
			task=task.name,
			event_type="workflow_transition",
			previous_state="Open",
			current_state="Working",
			actor=u("owner"),
			occurred_at=now_datetime(),
		)
		put("Anant Task Review Round", task="NO-SUCH-TASK", round_no=1, review_status="Approved")
		return task, tpl, hold

	def test_dry_run_then_import_then_again(self):
		task, tpl, hold = self.seed()

		dry = v1_import.run(dry_run=1)
		self.assertTrue(dry["dry_run"])
		self.assertEqual(dry["sections"]["reviews"]["new"], 2)
		self.assertEqual(dry["sections"]["reviews"]["skipped"], 1)
		self.assertFalse(frappe.db.exists("Anant Review Round", {"task": task.name}))
		self.assertFalse(frappe.db.exists("Anant Task Member", {"parent": task.name}))

		report = v1_import.run(dry_run=0)
		self.assertFalse(report["dry_run"])

		team = frappe.get_all(
			"Anant Task Member",
			filters={"parent": task.name},
			fields=["user", "member_role", "joined_via"],
			order_by="idx",
		)
		self.assertEqual(team[0].user, u("owner"))
		self.assertEqual(team[0].member_role, "Owner")
		self.assertEqual(team[1].joined_via, "Help request")

		self.assertEqual(frappe.db.get_value("Anant Check Template", tpl, "check_type"), "Safety")
		rounds = frappe.get_all(
			"Anant Review Round",
			filters={"task": task.name},
			fields=["round_no", "status", "decision", "submission_notes"],
			order_by="round_no",
		)
		self.assertEqual(
			[(r.round_no, r.status) for r in rounds], [(1, "Sent back"), (2, "Waiting for review")]
		)
		self.assertEqual(rounds[0].submission_notes, "photos")

		checks = frappe.get_all(
			"Anant Safety Check",
			filters={"task": task.name},
			fields=["name", "status", "stop_work", "recheck_of"],
			order_by="creation",
		)
		self.assertEqual([c.status for c in checks], ["Re-checked", "Failed"])
		self.assertEqual(checks[1].stop_work, 1)
		self.assertEqual(checks[1].recheck_of, checks[0].name)
		from anant.services.checks import stopping_check

		self.assertEqual(stopping_check(task.name), checks[1].name)

		ext = frappe.get_all(
			"Anant Deadline Extension", filters={"task": task.name}, fields=["status", "extra_days"]
		)
		self.assertEqual([(e.status, e.extra_days) for e in ext], [("Waiting for approval", 7)])
		self.assertEqual(
			frappe.db.get_value("Anant Handover", {"task": task.name}, ["status", "to_user"]),
			("Waiting for new owner", u("pm")),
		)
		self.assertEqual(
			frappe.db.get_value("Anant Collaboration Request", {"task": task.name}, "status"), "Accepted"
		)
		self.assertTrue(
			frappe.db.exists("Anant Activity", {"task": task.name, "reference_doctype": "Anant Task Event"})
		)

		again = v1_import.run(dry_run=0)
		for key, sec in again["sections"].items():
			self.assertEqual(sec["new"], 0, key)
		self.assertEqual(frappe.db.count("Anant Review Round", {"task": task.name}), 2)

	def test_next_review_round_follows_imported_rounds(self):
		task = self.make_task()
		for no in (1, 2):
			put(
				"Anant Task Review Round",
				task=task.name,
				round_no=no,
				review_status="Amendment Dispatched",
				submitted_by=u("owner"),
				pm_user=u("pm"),
				pm_decision="Request Amendment",
				pm_directive="Again",
			)
		v1_import.run(dry_run=0)
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_review_round"), 2)
		task.reload()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		self.assertEqual(
			frappe.db.get_value("Anant Review Round", reviews.open_round(task.name), "round_no"), 3
		)
