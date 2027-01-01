"""End-to-end tests of Anant's rules, run against a real site with the Projects app installed.

bench --site <test-site> run-tests --app anant
"""

import os
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today

from anant.constants import CAN_DECIDE, CAN_REVIEW
from anant.services import checks, levels, requests, reviews, team, workflows
from anant.services.access import clear_cache, grant, has_access, revoke, roles_with

PW = "Anant-test-1!"
USERS = {
	"owner": ("anant.owner@example.com", ["Anant Team Member"]),
	"helper": ("anant.helper@example.com", ["Anant Team Member"]),
	"pm": ("anant.pm@example.com", ["Anant Project Manager", "Projects User"]),
	"reviewer": ("anant.reviewer@example.com", ["Anant Reviewer"]),
	"qi": ("anant.qi@example.com", ["Anant Quality Inspector"]),
	"so": ("anant.so@example.com", ["Anant Safety Officer"]),
	"sitehead": ("anant.sitehead@example.com", ["Anant Site Head (test)"]),
	"qm": ("anant.qm@example.com", ["Anant Quality Manager"]),
	"sm": ("anant.sm@example.com", ["Anant Safety Manager"]),
	"pm2": ("anant.pm2@example.com", ["Anant Project Manager", "Projects User"]),
	"viewer": ("anant.viewer@example.com", ["Anant Viewer"]),
}
WF = "Anant With Review and Inspections"


def _exit_list(done=1):
	"""The exit checklist from Anant Settings, every line ticked (or not)."""
	from anant.services.settings import get_settings

	lines = [x.strip() for x in (get_settings().exit_checklist or "").splitlines() if x.strip()]
	if not lines:
		frappe.db.set_single_value("Anant Settings", "exit_checklist", "Notes written")
		frappe.clear_cache(doctype="Anant Settings")
		lines = ["Notes written"]
	return [{"item": x, "done": done} for x in lines]


@contextmanager
def granted(key, *roles):
	"""Give roles an Anant permission (a Custom DocPerm row, as Role Permission Manager does) for
	the length of the block, then take back what was given."""
	given = [role for role in roles if grant(key, role)]
	try:
		yield
	finally:
		for role in given:
			revoke(key, role)
		clear_cache()


@contextmanager
def taken_away(key, *roles):
	"""Take an Anant permission from roles for the length of the block, then give it back."""
	taken = [role for role in roles if revoke(key, role)]
	try:
		yield
	finally:
		for role in taken:
			grant(key, role)
		clear_cache()


def clear_meanings(*names):
	"""Take the Anant meanings off workflows' states, as if never set in the Workflow builder."""
	frappe.db.sql(
		"""update `tabWorkflow Document State` set anant_meaning=NULL, anant_level_label=NULL,
		anant_notify_manager=0 where parent in %(names)s""",
		{"names": names},
	)
	for name in names:
		frappe.clear_document_cache("Workflow", name)
	workflows.clear_meta_cache()


def take_all_access(*roles):
	"""Take every Anant permission from roles a test gave them."""
	from anant.constants import ACCESS_KEYS

	for key in ACCESS_KEYS:
		for role in roles:
			revoke(key, role)
	clear_cache()


def u(key):
	return USERS[key][0]



def drop_delegations(filters):
	"""Delete out of office records the way ending them does: the roles they lent come off first."""
	from anant.services import delegation_roles
	from anant.services.access import clear_delegation_cache

	for name in frappe.get_all("Anant Delegation", filters=filters, pluck="name"):
		delegation_roles.release(frappe.get_doc("Anant Delegation", name))
	frappe.db.delete("Anant Delegation", filters)
	clear_delegation_cache()

def delegate_and_accept(to_user, from_date, to_date, reason=None, company=None):
	"""Out of office from the signed-in user to `to_user`, accepted by `to_user`, as it is used."""
	from anant.api.task import answer_delegation, set_delegation
	from anant.services.access import clear_delegation_cache

	me = frappe.session.user
	doc = set_delegation(to_user, from_date, to_date, reason, company)
	frappe.set_user(to_user)
	answer_delegation(doc["name"], 1)
	frappe.set_user(me)
	clear_delegation_cache()
	return doc


class AnantTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not frappe.db.exists("Role", "Anant Site Head (test)"):
			frappe.get_doc(
				{"doctype": "Role", "role_name": "Anant Site Head (test)", "desk_access": 1}
			).insert()
		for email, roles in USERS.values():
			if not frappe.db.exists("User", email):
				user = frappe.get_doc(
					{
						"doctype": "User",
						"email": email,
						"first_name": email.split("@")[0].split(".")[1].title(),
						"send_welcome_email": 0,
						"user_type": "System User",
					}
				).insert()
				user.add_roles(*roles)
		settings = frappe.get_doc("Anant Settings")
		for key in (
			"enable_reviews",
			"enable_quality_checks",
			"enable_safety_checks",
			"enable_extensions",
			"enable_handover",
			"enable_collaboration",
		):
			settings.set(key, 1)
		settings.save()
		rows = workflows.suggested_rows(WF)
		_map, problems = workflows.save_map(WF, rows, None, activate=True)
		assert not problems, problems
		frappe.clear_cache()
		from anant.services import templates

		for tpl in ("Test panel check", "Test height check"):
			if not frappe.db.exists("Quality Inspection Template", tpl):
				safety = "height" in tpl
				templates.make_template(
					tpl,
					"Safety" if safety else "Quality",
					[
						{
							"check_point": "Harness worn" if safety else "Earth continuity",
							"answer_type": "Safe or not safe" if safety else "Reading",
							"max_value": 0 if safety else 1,
							"required": 1,
						},
					],
				)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.flags.anant_submission_notes = None
		# no test leaves a stand-in holding someone else's roles
		from anant.services import delegation_roles

		for name in frappe.get_all("Anant Delegation", filters={"roles_lent": ["is", "set"]}, pluck="name"):
			delegation_roles.release(frappe.get_doc("Anant Delegation", name))

	def make_task(self, owner="owner", helpers=()):
		frappe.set_user("Administrator")
		team = [{"user": u(owner), "member_role": "Owner", "share": 100}]
		for h in helpers:
			team.append({"user": u(h), "member_role": "Contributor", "share": 0})
		return frappe.get_doc(
			{
				"doctype": "Task",
				"subject": f"Anant test {frappe.generate_hash(length=6)}",
				"anant_team": team,
				"exp_end_date": add_days(today(), 5),
			}
		).insert()

	def legacy_task(self, **values):
		"""A task as file imports and older apps make it: no owner."""
		frappe.set_user("Administrator")
		frappe.flags.in_import = True
		try:
			return frappe.get_doc({"doctype": "Task", "subject": "Legacy task", **values}).insert()
		finally:
			frappe.flags.in_import = False

	def act(self, user_key, task, action, notes=None):
		frappe.set_user(u(user_key))
		if notes:
			frappe.flags.anant_submission_notes = notes
		from frappe.model.workflow import apply_workflow

		apply_workflow({"doctype": "Task", "name": task.name}, action)
		frappe.set_user("Administrator")
		task.reload()
		return task


class TestInstall(AnantTestCase):
	def test_everything_installed(self):
		for role in ("Anant Administrator", "Anant Project Manager", "Anant Safety Officer", "Anant Viewer"):
			self.assertTrue(frappe.db.exists("Role", role))
		for field in (
			"anant_stage",
			"anant_team",
			"anant_checks_required",
			"anant_review_round",
			"anant_rework_count",
		):
			self.assertTrue(frappe.get_meta("Task").has_field(field), field)
		self.assertFalse(frappe.get_meta("Task").has_field("anant_task_size"))
		self.assertEqual(frappe.get_meta("Task").get_field("anant_team").label, "Users")
		for field in ("anant_task", "anant_check_doctype", "anant_check"):
			self.assertTrue(frappe.get_meta("Quality Action").has_field(field), field)
		self.assertTrue(frappe.db.exists("Workflow", "Anant Simple"))
		self.assertTrue(
			frappe.db.exists(
				"Custom DocPerm", {"parent": "Quality Action", "role": "Anant Safety Officer", "create": 1}
			)
		)
		self.assertIn("Anant Project Manager", roles_with(CAN_DECIDE))
		self.assertTrue(frappe.db.exists("Permission Type", "anant_review_round_decide"))

	def test_settings_page_is_for_people_who_set_anant_up(self):
		from anant import install

		install.setup_settings_page_roles()
		page = frappe.get_doc("Page", "anant-settings")
		frappe.set_user(u("pm"))
		self.assertFalse(page.is_permitted())
		frappe.set_user("Administrator")
		self.assertTrue(page.is_permitted())

	def test_connections_have_their_own_tab(self):
		from anant import install

		meta = frappe.get_meta("Task", cached=False)
		tab = meta.get_field("anant_connections_tab")
		self.assertTrue(tab)
		self.assertEqual(tab.fieldtype, "Tab Break")
		self.assertEqual(tab.label, "Connections")
		self.assertTrue(tab.show_dashboard)
		# it is the last tab on the form, and the only one showing the connections
		tabs = [f for f in meta.fields if f.fieldtype == "Tab Break"]
		self.assertEqual(tabs[-1].fieldname, "anant_connections_tab")
		self.assertEqual([f.fieldname for f in tabs if f.show_dashboard], ["anant_connections_tab"])
		# migrate leaves it where it is
		before = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": "anant_connections_tab"}, "insert_after")
		install.setup_connections_tab()
		after = frappe.db.get_value("Custom Field", {"dt": "Task", "fieldname": "anant_connections_tab"}, "insert_after")
		self.assertEqual(before, after)

	def test_no_site_name_in_code(self):
		"""v1 hard-coded a site name in 88 files. v2 must not check the site name anywhere."""
		import os

		root = frappe.get_app_path("anant")
		for folder, _dirs, files in os.walk(root):
			for name in files:
				if name.endswith((".py", ".js")) and name != "test_anant.py":
					text = open(os.path.join(folder, name)).read()
					self.assertNotIn("techoerp.in", text, name)
					self.assertNotIn("frappe.local.site ==", text, name)


class TestAccess(AnantTestCase):
	def test_custom_role_gets_permission_and_screens(self):
		self.assertFalse(has_access(CAN_DECIDE, u("sitehead")))
		with granted(CAN_DECIDE, "Anant Site Head (test)"):
			self.assertTrue(has_access(CAN_DECIDE, u("sitehead")))
			# it is an ordinary role permission, visible in Role Permission Manager
			self.assertTrue(
				frappe.db.exists(
					"Custom DocPerm",
					{"parent": "Anant Review Round", "role": "Anant Site Head (test)", "permlevel": 0, "decide": 1},
				)
			)
			self.assertTrue(frappe.has_permission("Anant Review Round", "decide", user=u("sitehead")))
		self.assertFalse(has_access(CAN_DECIDE, u("sitehead")))
		# the screens open for every desk user and show what their permissions allow
		roles = frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": "anant-team-board"}, pluck="role")
		self.assertEqual(roles, ["Desk User"])


class TestTeamAndStages(AnantTestCase):
	def test_team_rules_and_sharing(self):
		task = self.make_task(helpers=["helper"])
		self.assertTrue(
			frappe.db.exists("DocShare", {"share_name": task.name, "user": u("helper"), "write": 1})
		)
		task.anant_team[1].share = 20
		self.assertRaises(frappe.ValidationError, task.save)
		task.reload()
		task.anant_team[1].member_role = "Owner"
		self.assertRaises(frappe.ValidationError, task.save)

	def test_stage_follows_workflow_state(self):
		task = self.make_task()
		self.assertEqual(task.workflow_state, "To Do")
		self.assertEqual(task.anant_stage, "Not started")
		task = self.act("owner", task, "Start")
		self.assertEqual(task.anant_stage, "In progress")

	def test_map_problems_are_plain(self):
		rows = workflows.suggested_rows(WF)
		for r in rows:
			r["is_closed"] = 0
			r["stage"] = "In progress" if r["stage"] == "Done" else r["stage"]
		wf_map = workflows.build_map(WF, rows)
		# no closed state does not stop the workflow from being used
		self.assertFalse(workflows.check_map_fatal(wf_map))


class TestReviewsAndChecks(AnantTestCase):
	def test_full_flow(self):
		task = self.make_task()
		checks.plan_check(task, "Test panel check")
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review", notes="Fixed the torque marks")
		rnd = frappe.get_doc("Anant Review Round", reviews.open_round(task.name))
		self.assertEqual(rnd.round_no, 1)
		self.assertEqual(rnd.submission_notes, "Fixed the torque marks")

		# the owner cannot decide on their own work
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, reviews.decide, rnd.name, "Approved")
		frappe.set_user(u("reviewer"))
		reviews.recommend(rnd.name, "Approve", "Looks right")
		frappe.set_user(u("pm"))
		reviews.decide(rnd.name, "Approved", "")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.workflow_state, "Inspection Pending")
		self.assertEqual(frappe.db.get_value("Anant Review Round", rnd.name, "status"), "Approved")

		qc_name = frappe.db.get_value("Anant Quality Inspection", {"task": task.name}, "name")
		qc = frappe.get_doc("Anant Quality Inspection", qc_name)
		self.assertEqual(qc.status, "Open")
		self.assertEqual(qc.inspector, u("qi"))
		self.assertTrue(frappe.db.exists("ToDo", {"reference_name": qc.name, "allocated_to": u("qi")}))

		# cannot complete while the check is open
		self.assertRaises(frappe.ValidationError, self.act, "pm", task, "Mark Complete")

		frappe.set_user(u("qi"))
		checks.save_readings(qc.doctype, qc.name, [{"idx": 1, "reading": "2.5"}], finish=True)
		qc.reload()
		self.assertEqual(qc.status, "Failed")
		qa = checks.raise_corrective_action(qc.doctype, qc.name)
		self.assertEqual(qa.anant_task, task.name)
		self.assertEqual(len(qa.resolutions), 1)
		re = checks.create_recheck(qc.doctype, qc.name)
		checks.save_readings(re.doctype, re.name, [{"idx": 1, "reading": "0.4"}], finish=True)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Anant Quality Inspection", qc.name, "status"), "Re-inspected")
		task = self.act("pm", task, "Mark Complete")
		self.assertEqual(task.anant_stage, "Done")

	def test_a_step_allowed_to_two_roles_is_offered_once(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		wf = frappe.get_doc("Workflow", WF)
		first = next(t for t in wf.transitions if t.state == task.workflow_state)
		extra = wf.append("transitions", {**{k: first.get(k) for k in ("state", "action", "next_state", "allow_self_approval")}, "allowed": "System Manager"})
		wf.save()
		try:
			frappe.set_user(u("pm"))
			frappe.get_doc("User", u("pm")).add_roles("System Manager")
			actions = [t["action"] for t in workflows.transitions_for(frappe.get_doc("Task", task.name))]
			self.assertEqual(len(actions), len(set(actions)))
			self.assertIn(first.action, actions)
		finally:
			frappe.set_user("Administrator")
			frappe.get_doc("User", u("pm")).remove_roles("System Manager")
			wf.reload()
			wf.transitions = [t for t in wf.transitions if t.name != extra.name]
			wf.save()

	def test_send_back_opens_round_two(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("pm"))
		self.assertRaises(
			frappe.ValidationError, reviews.decide, reviews.open_round(task.name), "Sent back", ""
		)
		reviews.decide(reviews.open_round(task.name), "Sent back", "Add photos")
		task.reload()
		self.assertEqual(task.anant_stage, "Changes needed")
		task = self.act("owner", task, "Resubmit")
		self.assertEqual(
			frappe.db.get_value("Anant Review Round", reviews.open_round(task.name), "round_no"), 2
		)

	def test_inspector_cannot_be_on_team(self):
		task = self.make_task(helpers=["qi"])
		check = checks.plan_check(task, "Test panel check")
		check.inspector = u("qi")
		self.assertRaises(frappe.ValidationError, check.save)

	def test_stop_work_blocks_moves(self):
		task = self.make_task()
		sc = checks.plan_check(task, "Test height check")
		checks.open_check(sc)
		frappe.set_user(u("so"))
		checks.stop_work(sc.name, "No edge protection")
		frappe.set_user("Administrator")
		self.assertRaises(frappe.ValidationError, self.act, "owner", task, "Start")
		frappe.set_user(u("so"))
		checks.save_readings(sc.doctype, sc.name, [{"idx": 1, "reading": "Safe"}], finish=True)
		frappe.set_user("Administrator")
		task = self.act("owner", task, "Start")
		self.assertEqual(task.anant_stage, "In progress")


class TestRequests(AnantTestCase):
	def test_deadline_extension(self):
		task = self.make_task()
		new_end = add_days(today(), 10)
		frappe.set_user(u("owner"))
		ext = requests.request_extension(task.name, new_end, "Late delivery")
		self.assertEqual(ext.extra_days, 5)
		self.assertRaises(frappe.PermissionError, requests.decide_extension, ext.name, True)
		frappe.set_user(u("pm"))
		requests.decide_extension(ext.name, True, "OK")
		frappe.set_user("Administrator")
		self.assertEqual(getdate(frappe.db.get_value("Task", task.name, "exp_end_date")), getdate(new_end))
		ext.reload()
		self.assertEqual((ext.status, ext.workflow_state, ext.decided_by), ("Approved", "Approved", u("pm")))
		self.assertTrue(frappe.db.exists("Comment", {"reference_name": ext.name, "comment_type": "Workflow"}))

	def test_an_approval_never_brings_the_due_date_back(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		ext = requests.request_extension(task.name, add_days(today(), 8), "Late delivery")
		# the date moves further while the request waits, as Techo RCC's time extension does
		frappe.set_user("Administrator")
		later = add_days(today(), 20)
		frappe.db.set_value("Task", task.name, "exp_end_date", later)
		frappe.set_user(u("pm"))
		self.assertEqual(requests.decide_extension(ext.name, True).status, "Approved")
		self.assertEqual(getdate(frappe.db.get_value("Task", task.name, "exp_end_date")), getdate(later))

	def test_more_approval_steps_come_from_the_workflow(self):
		from anant.services import extension_flow

		wf = frappe.get_doc("Workflow", extension_flow.WORKFLOW)
		before = ([s.as_dict() for s in wf.states], [t.as_dict() for t in wf.transitions])
		step = "Safety manager check (test)"
		if not frappe.db.exists("Workflow State", step):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": step}).insert()
		wf.append("states", {"state": step, "doc_status": "0", "allow_edit": "System Manager", "update_field": "status", "update_value": "Waiting for approval"})
		for t in wf.transitions:
			if t.state == "Waiting for approval" and t.action == "Approve":
				t.next_state = step
		for action, nxt in (("Approve", "Approved"), ("Reject", "Rejected")):
			wf.append("transitions", {"state": step, "action": action, "next_state": nxt, "allowed": "Anant Safety Manager", "allow_self_approval": 1})
		wf.save()

		def put_back():
			frappe.set_user("Administrator")
			wf.reload()
			wf.set("states", [{k: v for k, v in s.items() if k not in ("name", "parent")} for s in before[0]])
			wf.set("transitions", [{k: v for k, v in t.items() if k not in ("name", "parent")} for t in before[1]])
			wf.save()

		self.addCleanup(put_back)
		task = self.make_task()
		frappe.set_user(u("owner"))
		ext = requests.request_extension(task.name, add_days(today(), 12), "Crane delayed")
		frappe.set_user(u("pm"))
		ext = requests.decide_extension(ext.name, True, "Fine by me")
		self.assertEqual((ext.status, ext.workflow_state), ("Waiting for approval", step))
		self.assertIn(u("sm"), requests.step_approvers(ext))
		self.assertNotIn(u("pm"), requests.step_approvers(ext))
		self.assertRaises(frappe.PermissionError, requests.decide_extension, ext.name, True)
		frappe.set_user(u("sm"))
		ext = requests.decide_extension(ext.name, True)
		self.assertEqual(ext.status, "Approved")
		self.assertEqual(getdate(frappe.db.get_value("Task", task.name, "exp_end_date")), getdate(add_days(today(), 12)))

	def test_only_a_manager_hands_over(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("owner"))
		self.assertRaises(
			frappe.PermissionError, requests.start_handover, task.name, "Hand over", "Moving site", u("helper")
		)
		frappe.set_user(u("pm"))
		ho = requests.start_handover(task.name, "Hand over", "Moving site", to_user=u("helper"))
		self.assertEqual(ho.from_user, u("owner"))
		self.assertEqual(ho.status, "Waiting for new owner")
		frappe.set_user(u("helper"))
		ho = requests.respond_handover(ho.name, True)
		# accepting completes it: the manager who started it already decided
		self.assertEqual(ho.status, "Done")
		self.assertEqual(ho.decided_by, u("pm"))
		frappe.set_user("Administrator")
		task.reload()
		owner = [r.user for r in task.anant_team if r.member_role == "Owner"]
		self.assertEqual(owner, [u("helper")])
		self.assertNotIn(u("owner"), [r.user for r in task.anant_team])

	def test_owner_leaving_needs_new_owner_from_manager(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("owner"))
		# the person leaving cannot pick who takes over
		from anant.api.task import hand_over

		ho = frappe._dict(
			hand_over(task.name, "Leave this task", "Leaving", to_user=u("helper"), checklist=_exit_list())
		)
		self.assertFalse(ho.to_user)
		self.assertEqual(ho.status, "Waiting for approval")
		frappe.set_user(u("pm"))
		row = next(r for r in requests.approvals_for() if r["name"] == ho.name)
		self.assertEqual(row["needs_new_owner"], 1)
		self.assertRaises(frappe.ValidationError, requests.decide_handover, ho.name, True, "OK")
		requests.decide_handover(ho.name, True, "OK", to_user=u("helper"))
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual([(r.user, r.member_role) for r in task.anant_team], [(u("helper"), "Owner")])

	def test_ask_for_help_moves_share(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		req = requests.ask_for_help(task.name, u("helper"), "Need a hand", 30)
		frappe.set_user(u("helper"))
		requests.respond_help(req.name, True)
		frappe.set_user("Administrator")
		task.reload()
		shares = {r.user: r.share for r in task.anant_team}
		self.assertEqual(shares, {u("owner"): 70, u("helper"): 30})

	def test_leave_needs_checklist(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("helper"))
		self.assertRaises(
			frappe.ValidationError,
			requests.start_handover,
			task.name,
			"Leave this task",
			"Leaving",
			None,
			_exit_list(done=0),
		)
		# a made-up line does not stand in for the real checklist
		self.assertRaises(
			frappe.ValidationError,
			requests.start_handover,
			task.name,
			"Leave this task",
			"Leaving",
			None,
			[{"item": "Something else", "done": 1}],
		)
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user(u("pm"))
		requests.decide_handover(ho.name, True)
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual([r.user for r in task.anant_team], [u("owner")])



class TestRules(AnantTestCase):
	"""Anant Rules: administrator-set limits on every feature, enforced on the server."""

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all("Anant Rule", {"rule_name": ["like", "Test rule%"]}, pluck="name"):
			frappe.delete_doc("Anant Rule", name, force=True)
		drop_delegations({"from_user": u("pm")})
		super().tearDown()

	def rule(self, feature, limits, **values):
		frappe.set_user("Administrator")
		return frappe.get_doc(
			{
				"doctype": "Anant Rule",
				"rule_name": f"Test rule {frappe.generate_hash(length=5)}",
				"feature": feature,
				"sort_order": 1,
				"limits": [{"limit": lim, "value": val, "if_not_met": act} for lim, val, act in limits],
				**values,
			}
		).insert()

	def ask(self, task, days, user="owner", evidence=None):
		frappe.set_user(u(user))
		return requests.request_extension(task.name, add_days(task.exp_end_date, days), "Rain", evidence)

	# ------------------------------------------------------------ the rule form

	def test_a_rule_only_takes_its_features_limits_and_actions(self):
		bad = (
			("Deadline Extension", [("Maximum hand overs per task", 1, "Block")]),
			("Deadline Extension", [("Maximum days per request", 0, "Block")]),
			("Deadline Extension", [("Maximum days per request", 3, "Require approval")]),
			("Deadline Extension", [("Maximum days per request", 3, "Refer to higher approver")]),
			("Out of Office", [("Maximum days per period", 3, "Require approval")]),
			("Review", [("Maximum review rounds per task", 2, "Block"), ("Maximum review rounds per task", 3, "Block")]),
		)
		for feature, limits in bad:
			self.assertRaises(frappe.ValidationError, self.rule, feature, limits)
		self.assertRaises(frappe.ValidationError, self.rule, "Review", [], condition="priority ==")
		rule = self.rule("Deadline Extension", [("Evidence required", 5, "Block")])
		self.assertIsNone(rule.limits[0].value)  # Yes/No limits keep no value

	# ------------------------------------------------------------ deadline extension

	def test_extension_limit_that_blocks(self):
		self.rule("Deadline Extension", [("Maximum days per request", 3, "Block")])
		task = self.make_task()
		self.assertRaises(frappe.ValidationError, self.ask, task, 5)
		ext = self.ask(task, 2)
		self.assertEqual((ext.extension_rule is not None, ext.max_days, ext.needs_higher_approval), (True, 3, 0))

	def test_extension_owner_only_and_evidence(self):
		self.rule("Deadline Extension", [("Restricted to the Task Owner", 0, "Block"), ("Evidence required", 0, "Block")])
		task = self.make_task(helpers=["helper"])
		self.assertRaises(frappe.ValidationError, self.ask, task, 2, "helper", "/files/note.pdf")
		self.assertRaises(frappe.ValidationError, self.ask, task, 2)
		self.assertTrue(self.ask(task, 2, evidence="/files/note.pdf"))

	def test_condition_and_scope(self):
		from anant.services import extension_rules

		self.rule("Deadline Extension", [("Maximum days per request", 1, "Block")], condition='priority == "Urgent"')
		task = self.make_task()
		frappe.db.set_value("Task", task.name, "priority", "Medium")
		task.reload()
		self.assertIsNone(extension_rules.rule_for(task))
		frappe.db.set_value("Task", task.name, "priority", "Urgent")
		task.reload()
		self.assertTrue(extension_rules.rule_for(task))

	def test_extension_past_the_limit_goes_to_the_higher_approver(self):
		self.rule(
			"Deadline Extension",
			[("Maximum days per request", 3, "Refer to higher approver")],
			higher_approver_role="Anant Safety Manager",
		)
		task = self.make_task()
		ext = self.ask(task, 6)
		self.assertEqual((ext.needs_higher_approval, ext.higher_approver_role), (1, "Anant Safety Manager"))
		self.assertIn(u("sm"), requests.step_approvers(ext))
		self.assertNotIn(u("pm"), requests.step_approvers(ext))
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.PermissionError, requests.decide_extension, ext.name, True)
		frappe.set_user(u("sm"))
		ext = requests.decide_extension(ext.name, True, "Allowed this once")
		self.assertEqual((ext.status, ext.decided_by), ("Approved", u("sm")))
		self.assertEqual(getdate(frappe.db.get_value("Task", task.name, "exp_end_date")), getdate(add_days(task.exp_end_date, 6)))

	def test_the_approver_decides_the_days(self):
		self.rule("Deadline Extension", [("Maximum days per request", 5, "Block")])
		task = self.make_task()
		ext = self.ask(task, 4)
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, requests.decide_extension, ext.name, True, None, 7)
		ext = requests.decide_extension(ext.name, True, "Two days is enough", 2)
		self.assertEqual((ext.status, ext.asked_days, ext.extra_days), ("Approved", 4, 2))

	def test_maximum_extensions_per_task(self):
		self.rule("Deadline Extension", [("Maximum extensions per task", 1, "Block")])
		task = self.make_task()
		ext = self.ask(task, 2)
		frappe.set_user(u("pm"))
		requests.decide_extension(ext.name, True)
		task.reload()
		self.assertRaises(frappe.ValidationError, self.ask, task, 2)

	# ------------------------------------------------------------ hand over and leave

	def test_hand_over_limits(self):
		self.rule(
			"Hand Over",
			[("Maximum hand overs per task", 1, "Block"), ("Hand over instructions required", 0, "Require approval")],
		)
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("pm"))
		ho = requests.start_handover(task.name, "Hand over", "Moving site", to_user=u("helper"))
		self.assertIn("instructions", ho.rule_breaches)
		frappe.set_user(u("helper"))
		ho = requests.respond_handover(ho.name, True)
		self.assertEqual(ho.status, "Waiting for approval")
		# the manager who started it cannot also approve it
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, requests.decide_handover, ho.name, True)
		self.assertNotIn(ho.name, [r["name"] for r in requests.approvals_for()])
		frappe.set_user(u("pm2"))
		requests.decide_handover(ho.name, True, "Fine")
		frappe.set_user(u("pm"))
		self.assertRaises(
			frappe.ValidationError, requests.start_handover, task.name, "Hand over", "Back", u("owner"), None, None, "Notes"
		)

	def test_leave_limits(self):
		self.rule("Leave a Task", [("Not allowed for the Task Owner", 0, "Block")])
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.ValidationError, requests.start_handover, task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user(u("helper"))
		self.assertTrue(requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list()))

	# ------------------------------------------------------------ collaboration

	def test_collaboration_limits(self):
		self.rule(
			"Collaboration",
			[("Maximum share offered per request (%)", 20, "Block"), ("Maximum collaborators per task", 1, "Require approval")],
		)
		task = self.make_task()
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.ValidationError, requests.ask_for_help, task.name, u("helper"), "Need a hand", 30)
		first = requests.ask_for_help(task.name, u("helper"), "Need a hand", 10)
		self.assertEqual(first.status, "Waiting for answer")
		second = requests.ask_for_help(task.name, u("so"), "Need another", 0)
		self.assertEqual(second.status, "Waiting for approval")
		self.assertTrue(second.applied_rule and second.rule_breaches)

	def test_a_collaborator_who_left_frees_the_place(self):
		self.rule("Collaboration", [("Maximum collaborators per task", 1, "Block")])
		task = self.make_task()
		frappe.set_user(u("owner"))
		first = requests.ask_for_help(task.name, u("helper"), "Need a hand", 10)
		frappe.set_user(u("helper"))
		requests.respond_help(first.name, True)
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.ValidationError, requests.ask_for_help, task.name, u("so"), "Need another", 0)
		frappe.set_user("Administrator")
		task.reload()
		team.remove_member(task, u("helper"))
		task.flags.anant_internal = True
		task.save(ignore_permissions=True)
		frappe.set_user(u("owner"))
		self.assertTrue(requests.ask_for_help(task.name, u("so"), "Need another", 0))

	# ------------------------------------------------------------ out of office

	def test_out_of_office_limits(self):
		from anant.api.task import set_delegation

		self.rule(
			"Out of Office",
			[("Maximum days per period", 3, "Block"), ("Minimum notice before start (days)", 1, "Block"), ("Reason required", 0, "Block")],
		)
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, set_delegation, u("so"), today(), add_days(today(), 1), "Leave")
		self.assertRaises(frappe.ValidationError, set_delegation, u("so"), add_days(today(), 1), add_days(today(), 5), "Leave")
		self.assertRaises(frappe.ValidationError, set_delegation, u("so"), add_days(today(), 1), add_days(today(), 2))
		self.assertTrue(set_delegation(u("so"), add_days(today(), 1), add_days(today(), 2), "Leave"))

	def test_days_per_year_count_only_days_taken(self):
		from anant.api.task import end_delegation, set_delegation

		self.rule("Out of Office", [("Maximum days per calendar year", 10, "Block")])
		year = getdate(today()).year + 1
		frappe.set_user(u("pm"))
		doc = set_delegation(u("so"), f"{year}-03-01", f"{year}-03-08", "Leave")
		self.assertRaises(frappe.ValidationError, set_delegation, u("so"), f"{year}-05-01", f"{year}-05-05", "Leave")
		end_delegation(doc["name"])  # cancelled before it began: no days were taken
		self.assertTrue(set_delegation(u("so"), f"{year}-05-01", f"{year}-05-05", "Leave"))
		# over New Year, each year counts its own days: 4 in this one, 8 in the next
		self.assertTrue(set_delegation(u("so"), f"{year}-12-28", f"{year + 1}-01-08", "Leave"))
		self.assertRaises(frappe.ValidationError, set_delegation, u("so"), f"{year + 1}-02-01", f"{year + 1}-02-03", "Leave")

	# ------------------------------------------------------------ reviews

	def test_maximum_review_rounds(self):
		self.rule("Review", [("Maximum review rounds per task", 1, "Block")])
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Sent back", "Add photos")
		frappe.set_user("Administrator")
		task.reload()
		self.assertRaises(frappe.ValidationError, self.act, "owner", task, "Resubmit")

	def test_attachment_required_to_submit(self):
		self.rule("Review", [("Attachment required to submit", 0, "Block")])
		task = self.make_task()
		task = self.act("owner", task, "Start")
		self.assertRaises(frappe.ValidationError, self.act, "owner", task, "Submit for Review")
		frappe.get_doc(
			{"doctype": "File", "file_name": "work.txt", "content": "done", "attached_to_doctype": "Task", "attached_to_name": task.name}
		).insert(ignore_permissions=True)
		task = self.act("owner", task, "Submit for Review")
		self.assertTrue(reviews.open_round(task.name))

	# ------------------------------------------------------------ inspections

	def test_inspection_limits(self):
		self.rule(
			"Inspection",
			[
				("Maximum postponement (days)", 1, "Block"),
				("Waiver not allowed", 0, "Block"),
				("Notes required on a failed inspection", 0, "Block"),
				("Maximum re-inspections", 1, "Block"),
			],
			inspection_type="Quality",
		)
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.ValidationError, checks.postpone, check.doctype, check.name, add_days(today(), 3), "Rain")
		checks.postpone(check.doctype, check.name, add_days(today(), 1), "Rain")
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, checks.waive, check.doctype, check.name, "Not needed")
		frappe.set_user(u("qi"))
		self.assertRaises(
			frappe.ValidationError, checks.save_readings, check.doctype, check.name, [{"idx": 1, "reading": "2.5"}], None, True
		)
		checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "2.5"}], "Out of range", True)
		again = checks.create_recheck(check.doctype, check.name)
		checks.save_readings(again.doctype, again.name, [{"idx": 1, "reading": "2.5"}], "Still out", True)
		self.assertRaises(frappe.ValidationError, checks.create_recheck, again.doctype, again.name)


class TestProjectAccess(AnantTestCase):
	def test_team_member_moves_task_in_a_project(self):
		"""Changing a task's status checks Project select permission; Anant ships it for its roles."""
		company = frappe.db.get_value("Company", {}, "name")
		if not company:
			self.skipTest("needs a company (run the setup wizard on the test site)")
		project = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Anant test {frappe.generate_hash(length=5)}",
				"company": company,
			}
		).insert()
		task = self.make_task()
		task.project = project.name
		task.company = company
		task.save()
		task = self.act("owner", task, "Start")
		self.assertEqual(task.anant_stage, "In progress")


class TestStageBoard(AnantTestCase):
	"""The native Kanban board sets the Stage field; Anant turns that into a real move."""

	def test_board_is_installed(self):
		board = frappe.get_doc("Kanban Board", "Anant Stages")
		# the board shows the task workflow's own states
		self.assertEqual(board.field_name, workflows.state_field())
		self.assertEqual([c.column_name for c in board.columns], [s.state for s in frappe.get_doc("Workflow", WF).states])
		self.assertEqual(board.is_standard, "Yes")

	def test_drag_uses_a_workflow_step(self):
		from frappe.client import set_value

		task = self.make_task()
		frappe.set_user(u("owner"))
		set_value("Task", task.name, "anant_stage", "In progress")  # what the board sends on a drop
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.anant_stage, "In progress")
		self.assertEqual(task.workflow_state, "Working")

	def test_drag_without_a_step_is_refused(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		task = frappe.get_doc("Task", task.name)
		task.anant_stage = "Done"
		self.assertRaises(frappe.ValidationError, task.save)


class TestNoWorkflow(AnantTestCase):
	"""A site with no active Task workflow (the state column may not even exist) uses Task status."""

	def setUp(self):
		frappe.db.set_value("Workflow", WF, "is_active", 0)
		frappe.clear_cache(doctype="Task")
		frappe.clear_document_cache("Workflow", WF)

	def tearDown(self):
		super().tearDown()
		frappe.db.set_value("Workflow", WF, "is_active", 1)
		frappe.clear_cache(doctype="Task")
		frappe.clear_document_cache("Workflow", WF)

	def test_no_state_field(self):
		self.assertIsNone(workflows.active_workflow())
		self.assertIsNone(workflows.state_field())

	def test_screens_load_and_show_old_tasks(self):
		from anant.api import home
		from anant.services import backfill

		task = self.make_task()
		# a task made before Anant: no stage and no team, only Assigned To
		old = self.legacy_task(subject="Made before Anant", status="Working")
		frappe.db.set_value(
			"Task", old.name, {"anant_stage": None, "_assign": f'["{u("helper")}"]'}, update_modified=False
		)
		frappe.db.delete("Anant Task Member", {"parent": old.name})

		frappe.set_user(u("pm"))
		board = home.team_board()
		names = [t.name for tasks in board["by_stage"].values() for t in tasks]
		self.assertIn(task.name, names)
		self.assertIn(old.name, board["by_stage"]["In progress"] and names)
		frappe.set_user(u("owner"))
		home.my_work()

		frappe.set_user("Administrator")
		backfill.run()
		self.assertEqual(frappe.db.get_value("Task", old.name, "anant_stage"), "In progress")
		self.assertEqual(
			frappe.db.get_value("Anant Task Member", {"parent": old.name}, ["user", "member_role"]),
			(u("helper"), "Owner"),
		)
		frappe.set_user(u("helper"))
		mine = home.my_work()
		self.assertIn(old.name, [t.name for t in mine["by_stage"]["In progress"]])

	def test_drag_sets_task_status(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		task = frappe.get_doc("Task", task.name)
		task.anant_stage = "In progress"
		task.save()
		self.assertEqual(task.status, "Working")
		task.anant_stage = "In review"
		task.save()
		self.assertEqual(task.status, "Pending Review")
		self.assertEqual(task.anant_stage, "In review")

	def test_status_change_moves_stage(self):
		task = self.make_task()
		task.status = "Completed"
		task.save()
		self.assertEqual(task.anant_stage, "Done")


class TestBulkLoad(AnantTestCase):
	"""Other apps' fixtures can load Tasks during migrate, with links this site does not have."""

	def test_fixture_task_with_unknown_company(self):
		task = frappe.get_doc({"doctype": "Task", "subject": "Fixture task", "company": "No Such Company"})
		task.flags.ignore_links = True
		frappe.flags.in_migrate = True
		try:
			task.insert()
		finally:
			frappe.flags.in_migrate = False
		self.assertEqual(task.anant_stage, "Not started")
		self.assertFalse(frappe.db.exists("Anant Activity", {"task": task.name}))

	def test_log_ignores_broken_links(self):
		from anant.services import activity

		task = self.make_task()
		frappe.db.set_value("Task", task.name, "company", "No Such Company", update_modified=False)
		activity.log(task.name, "Stage change", "still logged")
		self.assertTrue(frappe.db.exists("Anant Activity", {"task": task.name, "summary": "still logged"}))


class TestPlannedChecks(AnantTestCase):
	def test_planned_checks_listed_and_opened(self):
		from anant.services import checks as checks_service

		task = self.make_task()
		check = checks_service.plan_check(task, "Test panel check")
		frappe.set_user(u("pm"))
		data = checks_service.inspector_list("Quality", include_planned=True)
		self.assertIn(check.name, [c.name for c in data["planned"]])
		opened = checks_service.open_planned("Anant Quality Inspection", check.name)
		self.assertEqual(opened.status, "Open")
		frappe.set_user("Administrator")
		frappe.db.set_value(
			"Anant Quality Inspection", check.name, "status", "Cancelled"
		)  # keep inspector load even


class TestPlannedChecksNoWorkflow(TestNoWorkflow):
	def test_review_opens_planned_checks(self):
		from anant.services import checks as checks_service

		task = self.make_task()
		check = checks_service.plan_check(task, "Test panel check")
		task = frappe.get_doc("Task", task.name)
		task.status = "Pending Review"
		task.save()
		self.assertEqual(frappe.db.get_value("Anant Quality Inspection", check.name, "status"), "Open")
		frappe.db.set_value(
			"Anant Quality Inspection", check.name, "status", "Cancelled"
		)  # keep inspector load even


class TestOldWorkflowCopy(AnantTestCase):
	"""A workflow built for v1: some conditions read records that are gone from the site."""

	OLD = "Anant test v1-style workflow"

	def make_old_workflow(self):
		if frappe.db.exists("Workflow", self.OLD):
			return frappe.get_doc("Workflow", self.OLD)
		for state in (
			"Open",
			"Working",
			"Submitted for Review",
			"Approved",
			"Amendment Required",
			"Completed",
			"Cancelled",
			"Pending Project Engineer Review",
		):
			if not frappe.db.exists("Workflow State", state):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert()
		for action in (
			"Start Work",
			"Submit for Review",
			"Approve",
			"Request Amendment",
			"Resubmit for Review",
			"Complete Task",
			"Cancel Task",
			"Recommend Approval",
		):
			if not frappe.db.exists("Workflow Action Master", action):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert()
		gone = 'frappe.db.get_value("Old Review Round That Is Gone", {"task": doc.name}, "name")'
		states = [
			("Open", "Open"),
			("Working", "Working"),
			("Submitted for Review", "Pending Review"),
			("Approved", "Pending Review"),
			("Amendment Required", "Working"),
			("Completed", "Completed"),
			("Cancelled", "Cancelled"),
			("Pending Project Engineer Review", "Pending Review"),
		]
		steps = [
			("Open", "Start Work", "Working", None),
			("Working", "Submit for Review", "Submitted for Review", f"not ({gone})"),
			("Submitted for Review", "Approve", "Approved", None),
			("Submitted for Review", "Request Amendment", "Amendment Required", f"not ({gone})"),
			("Amendment Required", "Resubmit for Review", "Submitted for Review", None),
			("Approved", "Complete Task", "Completed", None),
			("Working", "Cancel Task", "Cancelled", None),
			("Working", "Submit for Review", "Pending Project Engineer Review", gone),
			("Pending Project Engineer Review", "Recommend Approval", "Submitted for Review", gone),
		]
		return frappe.get_doc(
			{
				"doctype": "Workflow",
				"workflow_name": self.OLD,
				"document_type": "Task",
				"is_active": 0,
				"workflow_state_field": "workflow_state",
				"states": [
					{
						"state": s,
						"doc_status": "0",
						"allow_edit": "Desk User",
						"update_field": "status",
						"update_value": v,
					}
					for s, v in states
				],
				"transitions": [
					{"state": a, "action": b, "next_state": c, "allowed": "Desk User", "condition": d}
					for a, b, c, d in steps
				],
			}
		).insert()

	def test_broken_steps_found_and_copy_works(self):
		old = self.make_old_workflow()
		problems = workflows.broken_conditions(old)
		self.assertEqual(len(problems), 4)

		name = workflows.working_copy(old.name)
		copy = frappe.get_doc("Workflow", name)
		self.assertFalse(workflows.broken_conditions(copy))
		steps = {(t.state, t.action, t.next_state) for t in copy.transitions}
		self.assertIn(("Working", "Submit for Review", "Submitted for Review"), steps)
		self.assertIn(("Submitted for Review", "Request Amendment", "Amendment Required"), steps)
		self.assertFalse([t for t in copy.transitions if t.next_state == "Pending Project Engineer Review"])
		self.assertIn(
			("Pending Project Engineer Review", "Recommend Approval", "Submitted for Review"), steps
		)

		rows = workflows.suggested_rows(name)
		try:
			_map, problems = workflows.save_map(name, rows, None, activate=True)
			self.assertFalse(problems)
			self.assertEqual(workflows.active_workflow(), name)
			task = self.make_task()
			task = self.act("owner", task, "Start Work")
			self.assertEqual(task.anant_stage, "In progress")
			task = self.act("owner", task, "Submit for Review", notes="done")
			self.assertEqual(task.anant_stage, "In review")
			self.assertTrue(reviews.open_round(task.name))
		finally:
			workflows.set_workflow_active(WF)
			workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)


	def test_move_on_broken_workflow_says_what_to_do(self):
		from anant.api.task import move

		old = self.make_old_workflow()
		task = self.make_task()
		try:
			workflows.set_workflow_active(old.name)
			frappe.set_user(u("owner"))
			with self.assertRaisesRegex(frappe.ValidationError, "Create Working Copy"):
				move(task.name, "Start Work")
		finally:
			frappe.set_user("Administrator")
			workflows.set_workflow_active(WF)
			workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)


	def test_migrate_never_switches_or_copies_the_live_workflow(self):
		"""Audit F-01: migrate leaves a broken live workflow in place (shown as needing review) and
		makes no working copy; the administrator decides in Anant Settings."""
		old = self.make_old_workflow()
		try:
			workflows.set_workflow_active(old.name)
			copies = set(frappe.get_all("Workflow", filters={"name": ["like", f"{old.name} (working copy%"]}, pluck="name"))
			result = workflows.adopt_workflow()
			self.assertTrue(result["broken"])
			workflows.adopt_workflow()  # the next migrate
			self.assertEqual(workflows.active_workflow(), old.name)
			self.assertEqual(
				set(frappe.get_all("Workflow", filters={"name": ["like", f"{old.name} (working copy%"]}, pluck="name")), copies
			)
			# the Workflows tab of Anant Settings points the administrator at it
			from anant.api.settings import workflow_state

			self.assertIn(old.name, workflow_state()["needs_review"])
		finally:
			workflows.set_workflow_active(WF)
			workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)


class TestOutOfTheBox(AnantTestCase):
	def test_project_roles_get_permissions(self):
		from anant.constants import CAN_WORK
		from anant.services.access import access_roles

		roles = access_roles()
		self.assertIn("Projects User", roles[CAN_WORK])
		self.assertIn("Projects Manager", roles[CAN_DECIDE])


class TestTeamFromAssignment(AnantTestCase):
	def test_assigning_someone_puts_them_on_the_team(self):
		from frappe.desk.form.assign_to import add

		task = self.legacy_task(subject="Assigned later")
		self.assertFalse(task.anant_team)
		add({"doctype": "Task", "name": task.name, "assign_to": [u("owner")]})
		add({"doctype": "Task", "name": task.name, "assign_to": [u("helper")]})
		task.reload()
		self.assertEqual(
			[(m.user, m.member_role) for m in task.anant_team],
			[(u("owner"), "Owner"), (u("helper"), "Contributor")],
		)
		frappe.set_user(u("owner"))
		from anant.api.task import panel

		self.assertTrue(panel(task.name)["is_member"])


def _company():
	return frappe.db.get_value("Company", {"name": ["!=", "Anant Test Other Co"]}, "name")


def _project(company, label="Anant test"):
	frappe.set_user("Administrator")
	return frappe.get_doc(
		{
			"doctype": "Project",
			"project_name": f"{label} {frappe.generate_hash(length=5)}",
			"company": company,
		}
	).insert()


def _limit(user, doctype, value):
	frappe.get_doc(
		{
			"doctype": "User Permission",
			"user": user,
			"allow": doctype,
			"for_value": value,
			"apply_to_all_doctypes": 1,
		}
	).insert(ignore_permissions=True)
	frappe.clear_cache(user=user)


def _unlimit(*users):
	for user in users:
		frappe.db.delete("User Permission", {"user": user})
		frappe.clear_cache(user=user)


class TestAssuranceManagers(AnantTestCase):
	def test_permissions_and_doc_permissions(self):
		from anant.constants import CAN_MANAGE_QUALITY, CAN_MANAGE_SAFETY

		self.assertTrue(has_access(CAN_MANAGE_QUALITY, u("qm")))
		self.assertFalse(has_access(CAN_MANAGE_SAFETY, u("qm")))
		self.assertTrue(has_access(CAN_MANAGE_SAFETY, u("sm")))
		for doctype in ("Quality Inspection Template", "Quality Action"):
			self.assertTrue(frappe.has_permission(doctype, "write", user=u("qm")), doctype)
		# checks themselves change only through Anant's screens, never by hand
		self.assertTrue(frappe.has_permission("Anant Quality Inspection", "read", user=u("qm")))
		self.assertFalse(frappe.has_permission("Anant Quality Inspection", "write", user=u("qm")))
		self.assertFalse(frappe.has_permission("Anant Safety Inspection", "write", user=u("sm")))
		self.assertTrue(frappe.has_permission("Quality Action", "create", user=u("sm")))

	def test_quality_manager_runs_checks(self):
		from anant.api import home
		from anant.api import task as task_api

		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		frappe.set_user(u("qm"))
		data = task_api.check_list("Quality")
		self.assertTrue(data["can_manage"])
		self.assertIn(check.name, [c.name for c in data["planned"]])
		# a quality manager does not manage safety checks
		self.assertRaises(frappe.PermissionError, task_api.check_list, "Safety")
		opened = checks.open_planned(check.doctype, check.name)
		self.assertEqual(opened.status, "Open")
		checks.reassign(check.doctype, check.name, u("qi"))
		self.assertEqual(frappe.db.get_value(check.doctype, check.name, "inspector"), u("qi"))
		# the manager may record it in place of the inspector
		checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "0.5"}], finish=True)
		self.assertEqual(frappe.db.get_value(check.doctype, check.name, "status"), "Passed")
		self.assertTrue(home.reports()["total"] >= 1)

	def test_manager_cannot_record_on_own_task(self):
		task = self.make_task(helpers=["qm"])
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qm"))
		self.assertRaises(
			(frappe.ValidationError, frappe.PermissionError),
			checks.save_readings,
			check.doctype,
			check.name,
			[{"idx": 1, "reading": "0.5"}],
			True,
		)

	def test_safety_manager_stops_work(self):
		from anant.api import task as task_api

		task = self.make_task()
		sc = checks.plan_check(task, "Test height check")
		frappe.set_user(u("sm"))
		self.assertTrue(task_api.check_list("Safety")["can_manage"])
		checks.open_planned(sc.doctype, sc.name)
		checks.stop_work(sc.name, "No edge protection")
		frappe.set_user("Administrator")
		self.assertEqual(checks.stopping_check(task.name), sc.name)
		frappe.set_user(u("sm"))
		checks.save_readings(sc.doctype, sc.name, [{"idx": 1, "reading": "Safe"}], finish=True)
		frappe.set_user("Administrator")
		self.assertIsNone(checks.stopping_check(task.name))

	def test_team_member_cannot_open_planned(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		frappe.set_user(u("helper"))
		self.assertRaises(frappe.PermissionError, checks.open_planned, check.doctype, check.name)


def _reading_row(reading, low=0, high=0, answer="Reading", expected=None):
	"""A standard Quality Inspection Reading row for a point, answered with `reading`."""
	from anant.services import templates

	point = {"check_point": "Test point", "answer_type": answer, "expected_value": expected, "min_value": low, "max_value": high}
	return frappe._dict(templates.point_row(point), reading_value=reading)


def _judge(row):
	"""Pass, Fail, Not applicable or None, as the screens show it."""
	from anant.services import templates

	checks.evaluate(row)
	return templates.result_label(row) or None


class TestEvaluate(AnantTestCase):
	def row(self, reading, low=0, high=0, answer="Reading", expected=None):
		return _reading_row(reading, low, high, answer, expected)

	def test_readings(self):
		ev = _judge
		self.assertIsNone(ev(self.row("")))
		self.assertEqual(ev(self.row("N/A", 0, 1)), "Not applicable")
		self.assertEqual(ev(self.row("broken", 0, 1)), "Fail")
		self.assertEqual(ev(self.row("   ", 0, 1)), None)
		# min 0 is a real bound when a max is set
		self.assertEqual(ev(self.row("-1", 0, 5)), "Fail")
		self.assertEqual(ev(self.row("0", 0, 5)), "Pass")
		self.assertEqual(ev(self.row("5.0 mm", 0, 5)), "Pass")
		self.assertEqual(ev(self.row("5.1", 0, 5)), "Fail")
		# max 0 is a real bound with a negative min
		self.assertEqual(ev(self.row("1", -10, 0)), "Fail")
		# a min with no max (stored as 0)
		self.assertEqual(ev(self.row("7", 5, 0)), "Pass")
		self.assertEqual(ev(self.row("4", 5, 0)), "Fail")
		self.assertEqual(ev(self.row("1,200", 1000, 2000)), "Pass")
		# no range at all: any reading passes unless an expected value is set
		self.assertEqual(ev(self.row("anything")), "Pass")
		self.assertEqual(ev(self.row("ok", expected="OK")), "Pass")
		self.assertEqual(ev(self.row("bad", expected="OK")), "Fail")
		self.assertEqual(ev(self.row("Safe", answer="Safe or not safe")), "Pass")
		self.assertEqual(ev(self.row("no", answer="Yes or no")), "Fail")


class TestHelpRequests(AnantTestCase):
	def tearDown(self):
		super().tearDown()
		_unlimit(u("helper"), u("so"))

	def test_manager_not_on_team_can_ask(self):
		task = self.make_task()
		frappe.set_user(u("pm"))
		req = requests.ask_for_help(task.name, u("helper"), "Short of hands", 40)
		self.assertEqual(req.status, "Waiting for answer")
		self.assertEqual(req.share_giver, u("owner"))
		frappe.set_user(u("helper"))
		requests.respond_help(req.name, True)
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual({r.user: r.share for r in task.anant_team}, {u("owner"): 60, u("helper"): 40})
		self.assertNotIn(u("pm"), [r.user for r in task.anant_team])

	def test_share_cannot_be_offered_twice(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		requests.ask_for_help(task.name, u("helper"), "One", 60)
		self.assertRaises(frappe.ValidationError, requests.ask_for_help, task.name, u("so"), "Two", 50)
		self.assertRaises(frappe.ValidationError, requests.ask_for_help, task.name, u("helper"), "Again", 5)
		req = requests.ask_for_help(task.name, u("so"), "Two", 40)
		self.assertEqual(req.status, "Waiting for answer")

	def test_someone_outside_the_project_needs_approval(self):
		company = _company()
		if not company:
			self.skipTest("needs a company")
		here, elsewhere = _project(company), _project(company)
		_limit(u("helper"), "Project", elsewhere.name)
		task = self.make_task()
		task.project = here.name
		task.company = company
		task.save()

		frappe.set_user(u("owner"))
		req = requests.ask_for_help(task.name, u("helper"), "Need an electrician", 20)
		self.assertEqual(req.status, "Waiting for approval")
		self.assertFalse(frappe.db.exists("DocShare", {"share_name": task.name, "user": u("helper")}))
		# the invitee cannot answer yet, and a team member cannot approve
		frappe.set_user(u("helper"))
		self.assertRaises(frappe.ValidationError, requests.respond_help, req.name, True)
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, requests.decide_help, req.name, True)

		frappe.set_user(u("pm"))
		mine = [a for a in requests.approvals_for() if a.get("name") == req.name]
		self.assertEqual(len(mine), 1)
		self.assertEqual(mine[0]["kind"], "help")
		self.assertRaises(frappe.ValidationError, requests.decide_help, req.name, False, "")
		requests.decide_help(req.name, True, "Fine")
		frappe.set_user("Administrator")
		req.reload()
		self.assertEqual(req.status, "Waiting for answer")
		self.assertEqual(req.approved_by, u("pm"))
		self.assertTrue(frappe.db.exists("DocShare", {"share_name": task.name, "user": u("helper"), "read": 1}))
		# project access comes only when the invitee says yes
		self.assertFalse(
			frappe.db.exists("User Permission", {"user": u("helper"), "allow": "Project", "for_value": here.name})
		)
		frappe.set_user(u("helper"))
		requests.respond_help(req.name, True)
		frappe.set_user("Administrator")
		self.assertTrue(
			frappe.db.exists("User Permission", {"user": u("helper"), "allow": "Project", "for_value": here.name})
		)
		task.reload()
		self.assertIn(u("helper"), [r.user for r in task.anant_team])

	def test_manager_invite_outside_project_is_approved_at_once(self):
		company = _company()
		if not company:
			self.skipTest("needs a company")
		here, elsewhere = _project(company), _project(company)
		_limit(u("so"), "Project", elsewhere.name)
		task = self.make_task()
		task.project = here.name
		task.company = company
		task.save()
		frappe.set_user(u("pm"))
		req = requests.ask_for_help(task.name, u("so"), "Site safety walk")
		self.assertEqual(req.status, "Waiting for answer")
		self.assertEqual(req.approved_by, u("pm"))
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("DocShare", {"share_name": task.name, "user": u("so")}))


class TestCompanyIsolation(AnantTestCase):
	"""A manager limited to one company sees nothing from another company's projects."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company_b = "Anant Test Other Co"
		cls.company_a = frappe.db.get_value("Company", {"name": ["!=", cls.company_b]}, "name")
		if cls.company_a and not frappe.db.exists("Company", cls.company_b):
			currency, country = frappe.db.get_value(
				"Company", cls.company_a, ["default_currency", "country"]
			)
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": cls.company_b,
					"abbr": "ATOC",
					"default_currency": currency,
					"country": country,
				}
			).insert()
			frappe.db.commit()

	def tearDown(self):
		super().tearDown()
		_unlimit(u("pm2"))

	def test_lists_follow_company_permissions(self):
		from anant.api import home

		if not self.company_a:
			self.skipTest("needs a company")
		tasks = {}
		for key, company in (("a", self.company_a), ("b", self.company_b)):
			project = _project(company, f"Iso {key}")
			task = self.make_task()
			task.project = project.name
			task.company = company
			task.save()
			tasks[key] = task
			task = self.act("owner", task, "Start")
			self.act("owner", task, "Submit for Review")
			frappe.set_user(u("owner"))
			requests.request_extension(task.name, add_days(today(), 9), "Rain")
		frappe.set_user("Administrator")
		_limit(u("pm2"), "Company", self.company_a)
		a, b = tasks["a"].name, tasks["b"].name

		frappe.set_user(u("pm2"))
		board = home.team_board()
		seen = {t.name for rows in board["by_stage"].values() for t in rows}
		self.assertIn(a, seen)
		self.assertNotIn(b, seen)
		self.assertNotIn(tasks["b"].project, {p.name for p in board["projects"]})

		report_projects = {p["project"] for p in home.reports()["by_project"]}
		self.assertIn(tasks["a"].project, report_projects)
		self.assertNotIn(tasks["b"].project, report_projects)

		queue = {r.task for r in reviews.queue()}
		self.assertIn(a, queue)
		self.assertNotIn(b, queue)

		approval_tasks = {r["task"] for r in requests.approvals_for()}
		self.assertIn(a, approval_tasks)
		self.assertNotIn(b, approval_tasks)

		# Desk lists and the REST API: Decide "sees all" Anant records, but the standard Company
		# user permission still narrows them, because every Anant record carries its company
		for doctype in ("Anant Review Round", "Anant Deadline Extension"):
			listed = set(frappe.get_list(doctype, filters={"task": ["in", [a, b]]}, pluck="task"))
			self.assertIn(a, listed, doctype)
			self.assertNotIn(b, listed, doctype)
		# and so do the reports
		from anant.anant.report.anant_task_delivery.anant_task_delivery import execute

		reported = {row["task"] for row in execute({})[1]}
		self.assertIn(a, reported)
		self.assertNotIn(b, reported)

		self.assertRaises(frappe.PermissionError, home.team_board, tasks["b"].project)
		frappe.set_user(u("pm2"))
		self.assertRaises(frappe.PermissionError, reviews.decide, reviews.open_round(b), "Approved", "")


# ================================================================ Part A: rules


class TestAmendmentAndRework(AnantTestCase):
	def _submitted(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		return self.act("owner", task, "Submit for Review", notes="Done")

	def test_reason_required_everywhere_and_saved_on_task(self):
		from anant.api import task as task_api

		field = reviews._remarks_field()
		task = self._submitted()
		frappe.set_user(u("pm"))
		# Anant's own button
		self.assertRaises(frappe.ValidationError, task_api.move, task.name, "Send Back", "")
		# the standard Actions menu, with no remarks filled in
		self.assertRaises(frappe.ValidationError, self.act, "pm", task, "Send Back")
		frappe.set_user(u("pm"))
		task_api.move(task.name, "Send Back", "Joints not sealed")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.anant_stage, "Changes needed")
		self.assertEqual(task.get(field), "Joints not sealed")
		rnd = frappe.get_all(
			"Anant Review Round", filters={"task": task.name}, fields=["status", "decision_notes"]
		)[0]
		self.assertEqual((rnd.status, rnd.decision_notes), ("Sent back", "Joints not sealed"))
		# resubmitting clears the remarks, so the next send back needs a new reason
		task = self.act("owner", task, "Resubmit", notes="Sealed")
		self.assertFalse(task.get(field))
		# native action works once the remarks are filled in and saved
		frappe.db.set_value("Task", task.name, field, "Photos missing")
		task = self.act("pm", task, "Send Back")
		self.assertEqual(task.anant_stage, "Changes needed")
		self.assertEqual(
			frappe.db.get_value(
				"Anant Review Round", {"task": task.name, "round_no": 2}, "decision_notes"
			),
			"Photos missing",
		)

	def test_rework_count_counts_each_amendment_once(self):
		task = self._submitted()
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Sent back", "Fix one")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_rework_count"), 1)
		task.reload()
		task = self.act("owner", task, "Resubmit")
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Sent back", "Fix two")
		frappe.set_user("Administrator")
		task.reload()
		task = self.act("owner", task, "Resubmit")
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Approved", "")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_rework_count"), 2)
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_review_round"), 3)

	def test_backfill_patch_counts_old_rounds(self):
		from anant.patches.v2_0 import sync_rework_counts

		task = self._submitted()
		frappe.db.set_value("Anant Review Round", reviews.open_round(task.name), "status", "Sent back")
		frappe.db.set_value("Task", task.name, "anant_rework_count", 0)
		sync_rework_counts.execute()
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_rework_count"), 1)


class TestRenames(AnantTestCase):
	def test_helper_rows_become_contributors(self):
		from anant.patches.v2_0 import rename_helper_to_contributor

		task = self.make_task(helpers=["helper"])
		frappe.db.set_value(
			"Anant Task Member", {"parent": task.name, "user": u("helper")}, "member_role", "Helper"
		)
		rename_helper_to_contributor.execute()
		self.assertEqual(
			frappe.db.get_value("Anant Task Member", {"parent": task.name, "user": u("helper")}, "member_role"),
			"Contributor",
		)
		meta = frappe.get_meta("Task")
		self.assertEqual(meta.get_field("anant_team_tab").label, "Users")
		self.assertEqual(frappe.get_meta("Anant Settings").get_field("enable_collaboration").label, "Collaboration")

	def test_collaboration_is_logged_as_collaboration(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		requests.ask_for_help(task.name, u("helper"), "Cable pull", 10)
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Anant Activity", {"task": task.name, "activity_type": "Collaboration"}))


class TestTaskOwnerRequired(AnantTestCase):
	def test_create_needs_owner(self):
		self.assertRaises(
			frappe.ValidationError,
			frappe.get_doc({"doctype": "Task", "subject": "No owner"}).insert,
		)
		# templates are exempt
		frappe.get_doc({"doctype": "Task", "subject": "Template", "is_template": 1}).insert()

	def test_old_task_without_owner_cannot_start(self):
		task = self.legacy_task(subject="Old one")
		# a project manager who is not one of its users does not start a task at all
		self.assertRaises(frappe.PermissionError, self.act, "pm", task, "Start")
		# and nobody starts it while it has no owner
		from frappe.model.workflow import apply_workflow

		frappe.set_user("Administrator")
		self.assertRaises(frappe.ValidationError, apply_workflow, {"doctype": "Task", "name": task.name}, "Start")
		task.reload()
		task.append("anant_team", {"user": u("owner"), "member_role": "Owner", "share": 100})
		task.save()
		task = self.act("owner", task, "Start")
		self.assertEqual(task.anant_stage, "In progress")


# ================================================================ Part B: platform


def _company_settings(company, **values):
	frappe.set_user("Administrator")
	if frappe.db.exists("Anant Company Settings", company):
		doc = frappe.get_doc("Anant Company Settings", company)
	else:
		doc = frappe.get_doc({"doctype": "Anant Company Settings", "company": company})
	doc.update(values)
	doc.save() if not doc.is_new() else doc.insert()
	frappe.clear_document_cache("Anant Company Settings", company)
	return doc


class TestCheckOutcomes(AnantTestCase):
	def test_postpone_keeps_blocking_and_waive_clears(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.ValidationError, checks.postpone, check.doctype, check.name, add_days(today(), 2), "")
		checks.postpone(check.doctype, check.name, add_days(today(), 2), "Rain")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(check.doctype, check.name, "status"), "Postponed")
		self.assertIn(check.name, checks.blocking_checks(task.name))
		# the inspector cannot waive; someone on the task cannot either
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.PermissionError, checks.waive, check.doctype, check.name, "Not needed")
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, checks.waive, check.doctype, check.name, "")
		checks.waive(check.doctype, check.name, "Covered by the supplier test")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(check.doctype, check.name, "status"), "Waived")
		self.assertNotIn(check.name, checks.blocking_checks(task.name))

	def test_blind_audit_hides_the_inspector_from_the_team(self):
		from anant.api import task as task_api

		company = _company()
		if not company:
			self.skipTest("needs a company")
		_company_settings(company, hide_inspector_from_team=1)
		try:
			task = self.make_task()
			task.company = company
			task.save()
			check = checks.plan_check(task, "Test panel check")
			checks.open_check(check, u("qi"))
			frappe.set_user(u("owner"))
			row = task_api.panel(task.name)["checks"][0]
			self.assertIsNone(row.inspector)
			self.assertEqual(row.inspector_name, "Assigned Inspector")
			frappe.set_user(u("pm"))
			self.assertEqual(task_api.panel(task.name)["checks"][0].inspector, u("qi"))
		finally:
			_company_settings(company, hide_inspector_from_team=0)

	def test_certificates_are_installed(self):
		for name in ("Anant Quality Certificate", "Anant Safety Certificate"):
			self.assertTrue(frappe.db.exists("Print Format", name))


class TestDelegation(AnantTestCase):
	def tearDown(self):
		super().tearDown()
		drop_delegations({"from_user": u("pm")})
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()
		frappe.flags.anant_acting_for = None

	def _delegate(self):
		frappe.set_user(u("pm"))

		delegate_and_accept(u("so"), add_days(today(), -1), add_days(today(), 3), "Leave")
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()
		frappe.set_user("Administrator")

	def test_delegate_decides_and_log_says_so(self):
		from anant.services.access import has_access

		self.assertFalse(has_access(CAN_DECIDE, u("so")))
		self._delegate()
		self.assertTrue(has_access(CAN_DECIDE, u("so")))
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("so"))
		rows = [r for r in reviews.queue() if r.task == task.name]
		self.assertEqual(rows[0].acting_for, u("pm"))
		reviews.decide(rows[0].name, "Sent back", "Covering for the PM")
		frappe.set_user("Administrator")
		self.assertTrue(
			frappe.db.exists(
				"Anant Activity", {"task": task.name, "user": u("so"), "summary": ["like", "%acting for%"]}
			)
		)

	def test_delegate_cannot_act_on_the_absent_persons_task(self):
		self._delegate()
		task = self.make_task(helpers=["pm"])
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("so"))
		self.assertNotIn(task.name, [r.task for r in reviews.queue()])
		self.assertRaises(frappe.PermissionError, reviews.decide, reviews.open_round(task.name), "Approved", "")

	def test_the_stand_in_holds_the_roles_for_the_dates_only(self):
		from anant.api.task import answer_delegation, end_delegation, set_delegation
		from anant.services import delegation_roles
		from anant.services.access import acting_for

		pm_role = "Anant Project Manager"
		self.assertNotIn(pm_role, frappe.get_roles(u("so")))
		frappe.set_user(u("pm"))
		doc = set_delegation(u("so"), today(), add_days(today(), 3), "Leave")
		self.assertNotIn(pm_role, frappe.get_roles(u("so")))  # nothing until they accept
		frappe.set_user(u("so"))
		answer_delegation(doc["name"], 1)
		frappe.set_user("Administrator")
		frappe.clear_cache(user=u("so"))
		self.assertIn(pm_role, frappe.get_roles(u("so")))
		self.assertIn(pm_role, frappe.db.get_value("Anant Delegation", doc["name"], "roles_lent"))
		# still marked as acting for the person away
		self.assertEqual(acting_for(CAN_DECIDE, user=u("so")), u("pm"))
		# a save of their User record that drops the role is undone by the daily job
		frappe.db.delete("Has Role", {"parenttype": "User", "parent": u("so"), "role": pm_role})
		delegation_roles.daily()
		frappe.clear_cache(user=u("so"))
		self.assertIn(pm_role, frappe.get_roles(u("so")))
		# ended early: the role comes off, their own roles stay
		frappe.set_user(u("pm"))
		end_delegation(doc["name"])
		frappe.set_user("Administrator")
		frappe.clear_cache(user=u("so"))
		self.assertNotIn(pm_role, frappe.get_roles(u("so")))
		self.assertIn("Anant Safety Officer", frappe.get_roles(u("so")))

	def test_later_periods_start_and_finished_ones_end(self):
		from anant.api.task import answer_delegation, set_delegation
		from anant.services import delegation_roles

		pm_role = "Anant Project Manager"
		frappe.set_user(u("pm"))
		doc = set_delegation(u("so"), add_days(today(), 2), add_days(today(), 4))
		frappe.set_user(u("so"))
		answer_delegation(doc["name"], 1)
		frappe.set_user("Administrator")
		frappe.clear_cache(user=u("so"))
		self.assertNotIn(pm_role, frappe.get_roles(u("so")))  # not started yet
		frappe.db.set_value("Anant Delegation", doc["name"], {"from_date": today()})
		delegation_roles.daily()
		frappe.clear_cache(user=u("so"))
		self.assertIn(pm_role, frappe.get_roles(u("so")))
		frappe.db.set_value("Anant Delegation", doc["name"], {"from_date": add_days(today(), -3), "to_date": add_days(today(), -1)})
		delegation_roles.daily()
		frappe.clear_cache(user=u("so"))
		self.assertNotIn(pm_role, frappe.get_roles(u("so")))
		self.assertFalse(frappe.db.get_value("Anant Delegation", doc["name"], "roles_lent"))

	def test_the_delegate_accepts_first(self):
		from anant.api.task import answer_delegation, set_delegation
		from anant.services.access import clear_delegation_cache, has_access

		frappe.set_user(u("pm"))
		doc = set_delegation(u("so"), add_days(today(), -1), add_days(today(), 3), "Leave")
		clear_delegation_cache()
		self.assertFalse(has_access(CAN_DECIDE, u("so")))
		self.assertRaises(frappe.PermissionError, answer_delegation, doc["name"], 1)
		frappe.set_user(u("so"))
		self.assertIn(doc["name"], [r.name for r in requests.pending_for() if r.kind == "delegation"])
		self.assertRaises(frappe.ValidationError, answer_delegation, doc["name"], 0)
		answer_delegation(doc["name"], 1)
		clear_delegation_cache()
		self.assertTrue(has_access(CAN_DECIDE, u("so")))
		self.assertRaises(frappe.ValidationError, answer_delegation, doc["name"], 0, "Changed my mind")

	def test_a_declined_delegation_ends(self):
		from anant.api.task import answer_delegation, set_delegation
		from anant.services.access import clear_delegation_cache, has_access

		frappe.set_user(u("pm"))
		doc = set_delegation(u("so"), today(), add_days(today(), 2))
		frappe.set_user(u("so"))
		answer_delegation(doc["name"], 0, "On leave myself")
		clear_delegation_cache()
		self.assertFalse(has_access(CAN_DECIDE, u("so")))
		row = frappe.db.get_value("Anant Delegation", doc["name"], ["status", "active", "answer_notes"], as_dict=True)
		self.assertEqual((row.status, row.active, row.answer_notes), ("Declined", 0, "On leave myself"))

	def test_no_self_delegation_or_overlap(self):
		frappe.set_user(u("pm"))
		from anant.api.task import set_delegation

		self.assertRaises(frappe.ValidationError, set_delegation, u("pm"), today(), today())
		set_delegation(u("so"), today(), add_days(today(), 2))
		self.assertRaises(frappe.ValidationError, set_delegation, u("reviewer"), add_days(today(), 1), add_days(today(), 4))


class TestSla(AnantTestCase):
	def test_service_level_is_a_standard_agreement(self):
		from anant.services import sla

		sla.setup_service_levels()  # a new site gets these on install
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		rnd = reviews.open_round(task.name)
		doc = frappe.get_doc("Anant Review Round", rnd)
		self.assertEqual(doc.service_level_agreement, sla.agreement("Anant Review Round"))
		self.assertEqual(doc.agreement_status, "First Response Due")
		self.assertTrue(doc.sla_resolution_by)
		self.assertEqual(sla.sla_hours("Anant Review Round"), 24)

	def test_aging_and_one_alert_per_item(self):
		from erpnext.support.doctype.service_level_agreement.service_level_agreement import (
			fail_overdue_agreements,
		)

		from anant.services import sla

		sla.setup_service_levels()
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		rnd = reviews.open_round(task.name)
		late = frappe.utils.add_to_date(None, hours=-30)
		frappe.db.set_value(
			"Anant Review Round", rnd, {"submitted_on": late, "response_by": late, "sla_resolution_by": late}
		)
		frappe.set_user(u("pm"))
		row = next(r for r in reviews.queue() if r.name == rnd)
		self.assertEqual(row.sla_breached, 1)
		self.assertGreaterEqual(row.age_hours, 29)
		frappe.set_user("Administrator")
		# the standard hourly job fails the agreement, and the Notification tells the managers once
		fail_overdue_agreements()
		self.assertEqual(frappe.db.get_value("Anant Review Round", rnd, "agreement_status"), "Failed")
		told = {"document_type": "Anant Review Round", "document_name": rnd, "for_user": u("pm")}
		self.assertEqual(frappe.db.count("Notification Log", told), 1)
		fail_overdue_agreements()
		self.assertEqual(frappe.db.count("Notification Log", told), 1)

	def test_task_reminders_go_to_the_task_users(self):
		from anant.services import sla

		sla.setup_task_reminders()
		note = frappe.get_doc("Notification", "Anant task due today")
		self.assertEqual((note.document_type, note.event, note.date_changed), ("Task", "Days Before", "exp_end_date"))
		task = self.make_task(helpers=("helper",))
		frappe.db.set_value("Task", task.name, "exp_end_date", frappe.utils.now_datetime())
		self.assertIn(task.name, [d.name for d in note.get_documents_for_today()])
		recipients = note.get_list_of_recipients(frappe.get_doc("Task", task.name), {})[0]
		self.assertEqual(set(recipients), {u("owner"), u("helper")})

	def test_reminders_are_switched_in_settings(self):
		from anant.api import settings as settings_api
		from anant.services import sla

		sla.setup_task_reminders()
		name = "Anant task late"
		frappe.db.set_value("Notification", name, "enabled", 0)
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.PermissionError, settings_api.set_task_reminder, name, 1)
		frappe.set_user("Administrator")
		rows = {r["name"]: r for r in settings_api.set_task_reminder(name, 1)}
		self.assertEqual(rows[name]["enabled"], 1)
		self.assertEqual(frappe.db.get_value("Notification", name, "enabled"), 1)
		settings_api.set_task_reminder(name, 0)
		self.assertEqual(frappe.db.get_value("Notification", name, "enabled"), 0)
		# only Anant's two reminders; one that was deleted is made again when it is switched on
		self.assertRaises(frappe.ValidationError, settings_api.set_task_reminder, "Some other notification", 1)
		frappe.delete_doc("Notification", name, force=True)
		rows = {r["name"]: r for r in settings_api.task_reminders()}
		self.assertFalse(rows[name]["exists"])
		settings_api.set_task_reminder(name, 1)
		self.assertEqual(frappe.db.get_value("Notification", name, "enabled"), 1)
		settings_api.set_task_reminder(name, 0)

class TestDependencies(AnantTestCase):
	def test_blocked_until_predecessor_done(self):
		from anant.api import home

		company = _company()
		if not company:
			self.skipTest("needs a company")
		_company_settings(company, block_start_on_dependencies=1)
		try:
			first = self.make_task()
			first.company = company
			first.save()
			second = self.make_task()
			second.company = company
			second.append("depends_on", {"task": first.name})
			second.save()
			frappe.set_user(u("owner"))
			row = next(t for t in home.my_work()["by_stage"]["Not started"] if t.name == second.name)
			self.assertEqual([b["task"] for b in row.blocked_by], [first.name])
			self.assertRaises(frappe.ValidationError, self.act, "owner", second, "Start")
			frappe.db.set_value("Task", first.name, {"anant_stage": "Done", "status": "Completed"})
			second = self.act("owner", second, "Start")
			self.assertEqual(second.anant_stage, "In progress")
		finally:
			_company_settings(company, block_start_on_dependencies=0)


class TestBulkAndReports(AnantTestCase):
	def test_bulk_actions_report_each_task(self):
		from anant.api import task as task_api

		legacy = self.legacy_task(subject="No owner yet")
		normal = self.make_task()
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, task_api.bulk_assign_owner, [normal.name], u("helper"))
		frappe.set_user(u("pm"))
		out = task_api.bulk_assign_owner([legacy.name, normal.name, "NO-SUCH-TASK"], u("helper"))
		self.assertEqual(sorted(out["succeeded"]), sorted([legacy.name, normal.name]))
		self.assertEqual([f["task"] for f in out["failed"]], ["NO-SUCH-TASK"])
		frappe.set_user("Administrator")
		for name in (legacy.name, normal.name):
			self.assertEqual(
				frappe.db.get_value("Anant Task Member", {"parent": name, "member_role": "Owner"}, "user"),
				u("helper"),
			)
		frappe.set_user(u("pm"))
		self.assertIn("Test panel check", [t.name for t in task_api.check_templates()])
		out = task_api.bulk_add_check([normal.name], "Test panel check")
		self.assertEqual(out["succeeded"], [normal.name])
		self.assertRaises(frappe.ValidationError, task_api.bulk_move, [normal.name], "Changes needed", "")
		out = task_api.bulk_move([normal.name, legacy.name], "In progress")
		self.assertEqual(len(out["succeeded"]) + len(out["failed"]), 2)

	def test_reports_dates_and_first_pass_yield(self):
		from anant.api import home

		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Approved", "")
		data = home.reports()
		self.assertIsNotNone(data["first_pass"]["percent"])
		self.assertIn("cycle_time", data)
		self.assertIn("failing_points", data)
		self.assertEqual(home.reports(from_date=add_days(today(), 2))["total"], 0)


class TestDrawer(AnantTestCase):
	def test_drawer_detail_and_comment(self):
		from anant.api import task as task_api

		task = self.make_task()
		frappe.set_user(u("owner"))
		task_api.add_comment(task.name, "Cables <b>arrived</b>")
		d = task_api.drawer_detail(task.name)
		for key in ("subject", "rework_count", "amendment_remarks", "blocked_by", "comments", "attachments", "activity"):
			self.assertIn(key, d)
		self.assertEqual(d["comments"][0]["text"], "Cables <b>arrived</b>")
		self.assertFalse(d["can_handover"])
		frappe.set_user(u("pm"))
		self.assertTrue(task_api.drawer_detail(task.name)["can_handover"])

	def _mention(self, user):
		return (
			f'<p>Please check <span class="mention" data-id="{user}" data-value="Someone" data-denotation-char="@">'
			f"<span>@Someone</span></span></p>"
		)

	def test_a_comment_mentions_people_who_can_open_the_task(self):
		from anant.api import task as task_api

		task = self.make_task(helpers=("helper",))
		outsider = "anant.nomention@example.com"
		if not frappe.db.exists("User", outsider):
			frappe.get_doc(
				{"doctype": "User", "email": outsider, "first_name": "Nomention", "send_welcome_email": 0, "user_type": "System User"}
			).insert()
			frappe.get_doc("User", outsider).add_roles("Employee")
		frappe.set_user(u("owner"))
		found = [r.id for r in task_api.mention_users(task.name, u("helper"))]
		self.assertEqual(found, [u("helper")])
		self.assertEqual(task_api.mention_users(task.name, outsider), [])
		self.assertRaises(frappe.ValidationError, task_api.add_comment, task.name, self._mention(outsider), 1)
		self.assertRaises(frappe.ValidationError, task_api.add_comment, task.name, "<p><br></p>", 1)
		task_api.add_comment(task.name, self._mention(u("helper")) + "<script>alert(1)</script>", 1)
		told = {"document_type": "Task", "document_name": task.name, "for_user": u("helper"), "type": "Mention"}
		self.assertEqual(frappe.db.count("Notification Log", told), 1)
		comment = task_api.drawer_detail(task.name)["comments"][0]
		self.assertIn("mention", comment["html"])
		self.assertNotIn("<script", comment["html"])

	def test_drawer_says_who_may_attach_files(self):
		from anant.api import task as task_api

		task = self.make_task()
		frappe.set_user(u("owner"))
		self.assertEqual(
			task_api.drawer_detail(task.name)["can_attach"], bool(frappe.has_permission("Task", "write", task.name))
		)

	def test_review_queue_lists_the_task_files(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		frappe.get_doc(
			{
				"doctype": "File", "file_name": "layout.txt", "content": "layout", "is_private": 1,
				"attached_to_doctype": "Task", "attached_to_name": task.name,
			}
		).insert()
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("pm"))
		row = next(r for r in reviews.queue() if r.task == task.name)
		self.assertEqual(len(row.attachments), 1)
		self.assertTrue(row.attachments[0].file_url)


class TestBulkApprove(AnantTestCase):
	def _extension(self, days=3):
		task = self.make_task()
		frappe.set_user(u("owner"))
		return task, requests.request_extension(task.name, add_days(today(), 5 + days), "Material is late")

	def test_approves_each_request_as_asked(self):
		from anant.api import task as task_api

		first, one = self._extension(3)
		second, two = self._extension(4)
		frappe.set_user(u("owner"))
		out = task_api.bulk_approve([one.name])  # nobody approves a request on their own task
		self.assertEqual((out["succeeded"], len(out["failed"])), ([], 1))
		self.assertEqual(frappe.db.get_value(one.doctype, one.name, "status"), "Waiting for approval")
		frappe.set_user(u("pm"))
		out = task_api.bulk_approve([one.name, "NO-SUCH-REQUEST", two.name])
		self.assertEqual(out["succeeded"], [one.name, two.name])
		self.assertEqual([f["task"] for f in out["failed"]], ["NO-SUCH-REQUEST"])
		for task, ext, days in ((first, one, 8), (second, two, 9)):
			self.assertEqual(frappe.db.get_value(ext.doctype, ext.name, "status"), "Approved")
			self.assertEqual(str(frappe.db.get_value("Task", task.name, "exp_end_date"))[:10], str(add_days(today(), days))[:10])
		out = task_api.bulk_approve([one.name])
		self.assertEqual(len(out["failed"]), 1)

	def test_a_request_that_needs_a_choice_is_left_alone(self):
		from anant.api import task as task_api

		task = self.make_task(helpers=("helper",))
		frappe.set_user(u("owner"))  # the owner leaves: the manager has to pick who takes over
		ho = requests.start_handover(task.name, "Leave this task", "Moving to another site", None, _exit_list())
		frappe.set_user(u("pm"))
		row = next(r for r in requests.approvals_for() if r["name"] == ho.name)
		self.assertEqual((row["needs_new_owner"], row["can_bulk"]), (1, 0))
		out = task_api.bulk_approve([ho.name])
		self.assertEqual((out["succeeded"], len(out["failed"])), ([], 1))
		self.assertEqual(frappe.db.get_value(ho.doctype, ho.name, "status"), "Waiting for approval")

	def test_a_request_past_a_rule_limit_is_left_alone(self):
		row = {"kind": "extension", "actionable": 1, "extra_days": 3}
		self.assertTrue(requests._can_bulk(row))
		self.assertFalse(requests._can_bulk({**row, "rule_breaches": "Maximum days per request"}))
		self.assertFalse(requests._can_bulk({**row, "needs_higher_approval": 1}))
		self.assertFalse(requests._can_bulk({"kind": "leave", "actionable": 1, "checklist": [{"item": "a", "done": 0}]}))


LEVELS_WF = "Anant Test Two Level Review"


class TestReviewLevels(AnantTestCase):
	"""Tech Lead reviews first and recommends; the Team Lead makes the final decision."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		email = "anant.techlead@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Techlead", "send_welcome_email": 0, "user_type": "System User"}
			).insert()
			user.add_roles("Anant Reviewer", "Projects User")
		states = ["To Do", "Working", "Tech Lead Review", "Team Lead Review", "Changes Needed", "Completed", "Cancelled"]
		for s in states:
			if not frappe.db.exists("Workflow State", s):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": s}).insert()
		for a in ("Start", "Submit for Review", "Recommend Approval", "Recommend Amendment", "Approve", "Request Amendment", "Resubmit", "Cancel Task"):
			if not frappe.db.exists("Workflow Action Master", a):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": a}).insert()
		if not frappe.db.exists("Workflow", LEVELS_WF):
			tm, rv, pm = "Anant Team Member", "Anant Reviewer", "Anant Project Manager"
			frappe.get_doc(
				{
					"doctype": "Workflow",
					"workflow_name": LEVELS_WF,
					"document_type": "Task",
					"is_active": 0,
					"workflow_state_field": "workflow_state",
					"send_email_alert": 0,
					"states": [{"state": s, "doc_status": "0", "allow_edit": tm if i < 2 else pm} for i, s in enumerate(states)],
					"transitions": [
						{"state": "To Do", "action": "Start", "next_state": "Working", "allowed": tm, "allow_self_approval": 1},
						{"state": "Working", "action": "Submit for Review", "next_state": "Tech Lead Review", "allowed": tm, "allow_self_approval": 1},
						{"state": "Tech Lead Review", "action": "Recommend Approval", "next_state": "Team Lead Review", "allowed": rv, "allow_self_approval": 1},
						{"state": "Tech Lead Review", "action": "Recommend Amendment", "next_state": "Team Lead Review", "allowed": rv, "allow_self_approval": 1},
						{"state": "Team Lead Review", "action": "Approve", "next_state": "Completed", "allowed": pm, "allow_self_approval": 1},
						{"state": "Team Lead Review", "action": "Request Amendment", "next_state": "Changes Needed", "allowed": pm, "allow_self_approval": 1},
						{"state": "Changes Needed", "action": "Resubmit", "next_state": "Tech Lead Review", "allowed": tm, "allow_self_approval": 1},
						{"state": "Working", "action": "Cancel Task", "next_state": "Cancelled", "allowed": pm, "allow_self_approval": 1},
					],
				}
			).insert()

	def setUp(self):
		frappe.set_user("Administrator")
		rows = workflows.suggested_rows(LEVELS_WF)
		_map, problems = workflows.save_map(LEVELS_WF, rows, None, activate=True)
		self.assertFalse(problems, problems)
		frappe.clear_cache()

	def tearDown(self):
		super().tearDown()
		workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)
		frappe.clear_cache()

	def submitted(self, project=None):
		task = self.make_task()
		if project:
			frappe.db.set_value("Task", task.name, "project", project)
			task.reload()
		task = self.act("owner", task, "Start")
		return self.act("owner", task, "Submit for Review")

	def test_levels_are_found_in_workflow_order(self):

		wf_map = workflows.get_map(None)
		found = levels.describe(wf_map)
		self.assertEqual([(lv["level"], lv["workflow_state"], lv["final"]) for lv in found],
			[(1, "Tech Lead Review", False), (2, "Team Lead Review", True)])
		self.assertEqual(found[0]["roles"], ["Anant Reviewer"])

	def test_tech_lead_then_team_lead(self):

		task = self.submitted()
		self.assertEqual(task.anant_stage, "In review")
		rnd = reviews.open_round(task.name)
		self.assertEqual(frappe.db.get_value("Anant Review Round", rnd, "current_level"), 1)
		# the Tech Lead is told which level is waiting
		subject = frappe.db.get_value(
			"Notification Log", {"for_user": "anant.techlead@example.com", "document_name": task.name}, "subject"
		)
		self.assertIn("is pending your review (Level 1 of 2: Tech Lead Review)", subject or "")
		# the Team Lead cannot decide before the Tech Lead
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, reviews.decide, rnd, "Approved", "")
		# the Tech Lead recommends with the workflow's own step
		frappe.set_user("anant.techlead@example.com")
		levels.act(rnd, "Recommend Approval", "Looks right")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.workflow_state, "Team Lead Review")
		self.assertEqual(task.anant_review_via, "1")
		doc = frappe.get_doc("Anant Review Round", rnd)
		self.assertEqual((doc.status, doc.current_level), ("Recommended", 2))
		self.assertEqual([(s.level, s.outcome) for s in doc.steps], [(1, "Recommended approval")])
		# the Tech Lead cannot also make the final decision
		frappe.set_user("anant.techlead@example.com")
		self.assertRaises(Exception, levels.act, rnd, "Approve", "")
		frappe.set_user(u("pm"))
		reviews.decide(rnd, "Approved", "Good")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.anant_stage, "Done")
		doc = frappe.get_doc("Anant Review Round", rnd)
		self.assertEqual(doc.status, "Approved")
		self.assertEqual([s.outcome for s in doc.steps], ["Recommended approval", "Approved"])
		self.assertFalse(task.anant_review_via)

	def test_one_level_per_round_with_the_standard_buttons_too(self):
		"""The person who recommended at level 1 cannot approve at level 2 with the standard
		workflow button either (not only from the Review Queue)."""
		from frappe.model.workflow import apply_workflow


		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.techlead@example.com")
		levels.act(rnd, "Recommend Approval", "Looks right")
		frappe.set_user("Administrator")
		frappe.get_doc("User", "anant.techlead@example.com").add_roles("Anant Project Manager")
		self.addCleanup(lambda: frappe.get_doc("User", "anant.techlead@example.com").remove_roles("Anant Project Manager"))
		frappe.set_user("anant.techlead@example.com")
		self.assertRaises(frappe.PermissionError, apply_workflow, {"doctype": "Task", "name": task.name}, "Approve")
		frappe.set_user("Administrator")

	def test_recommend_at_earlier_level_moves_workflow_and_needs_reason(self):
		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.techlead@example.com")
		self.assertRaises(frappe.ValidationError, reviews.recommend, rnd, "Changes needed", "")
		reviews.recommend(rnd, "Changes needed", "Fix the drawing")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.workflow_state, "Team Lead Review")
		step = frappe.get_doc("Anant Review Round", rnd).steps[0]
		self.assertEqual((step.action, step.outcome, step.notes), ("Recommend Amendment", "Recommended changes", "Fix the drawing"))

	def test_owner_sees_tech_lead_changes(self):
		from anant.api.home import my_work

		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.techlead@example.com")
		reviews.recommend(rnd, "Changes needed", "Fix the cable schedule")
		frappe.set_user("Administrator")
		task.reload()
		fb = levels.feedback(task)
		self.assertEqual((fb["outcome"], fb["notes"], fb["open"]), ("Recommended changes", "Fix the cable schedule", True))
		frappe.set_user(u("owner"))
		waiting = [w for w in my_work()["waiting"] if w.get("task") == task.name]
		frappe.set_user("Administrator")
		self.assertEqual(waiting[0]["reason"], "Fix the cable schedule")

	def test_team_lead_sends_back_with_reason(self):

		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.techlead@example.com")
		levels.act(rnd, "Recommend Approval", "")
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, levels.act, rnd, "Request Amendment", "")
		levels.act(rnd, "Request Amendment", "Wrong size")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.anant_stage, "Changes needed")
		self.assertEqual(reviews.amendment_remarks(task), "Wrong size")
		self.assertEqual(task.anant_rework_count, 1)
		doc = frappe.get_doc("Anant Review Round", rnd)
		self.assertEqual(doc.status, "Sent back")
		self.assertEqual(doc.steps[-1].outcome, "Sent back")

	def test_standard_workflow_buttons_are_recorded(self):
		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.techlead@example.com")
		from frappe.model.workflow import apply_workflow

		apply_workflow({"doctype": "Task", "name": task.name}, "Recommend Approval")
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Anant Review Round", rnd)
		self.assertEqual([(s.action, s.outcome) for s in doc.steps], [("Recommend Approval", "Recommended approval")])

	def test_project_can_skip_earlier_levels(self):
		project = frappe.get_doc({"doctype": "Project", "project_name": f"Skip {frappe.generate_hash(length=5)}",
			"company": _company(), "anant_skip_early_review": 1}).insert()
		task = self.submitted(project.name)
		self.assertEqual(task.workflow_state, "Team Lead Review")
		doc = frappe.get_doc("Anant Review Round", reviews.open_round(task.name))
		self.assertEqual(doc.current_level, 2)
		self.assertEqual(doc.steps[0].outcome, "Skipped")

	def test_reviewer_covering_for_pm_decides_at_final_level(self):
		from anant.services.access import acting_roles, clear_delegation_cache

		frappe.set_user(u("pm"))
		delegate_and_accept(u("reviewer"), add_days(today(), -1), add_days(today(), 3), "Leave")
		clear_delegation_cache()
		try:
			task = self.submitted()
			rnd = reviews.open_round(task.name)
			frappe.set_user("anant.techlead@example.com")
			levels.act(rnd, "Recommend Approval", "")
			# the reviewer reviews on their own, but at the final level they decide for the PM
			frappe.set_user(u("reviewer"))
			rows = [r for r in reviews.queue() if r.task == task.name]
			self.assertEqual(rows[0].acting_for, u("pm"))
			self.assertIn("Approve", [a["action"] for a in rows[0].actions])
			levels.act(rnd, "Approve", "Covering for the PM")
			self.assertIsNone(frappe.flags.anant_acting_for)
			# borrowing roles never brings in an administrator role
			with acting_roles("Administrator"):
				self.assertNotIn("System Manager", frappe.get_roles())
				self.assertNotIn("Anant Administrator", frappe.get_roles())
			frappe.set_user("Administrator")
			task.reload()
			self.assertEqual(task.anant_stage, "Done")
			self.assertTrue(
				frappe.db.exists(
					"Anant Activity", {"task": task.name, "user": u("reviewer"), "summary": ["like", "%acting for%"]}
				)
			)
		finally:
			frappe.set_user("Administrator")
			drop_delegations({"from_user": u("pm")})
			clear_delegation_cache()

	def test_v1_conditions_are_translated(self):
		from anant.legacy import v1_workflow

		t = v1_workflow.translate_v1_condition
		self.assertIsNone(t('frappe.db.get_value("Anant Task Review Round", {"task": doc.name, "review_status": \'Pending PE Review\'}, "name")'))
		self.assertEqual(t('frappe.db.get_value("Anant Task Review Round", {"review_status": \'Pending PM Decision\'}, "name")'), "doc.anant_review_via")
		self.assertEqual(t('not (frappe.db.get_value("Anant Task Review Round", {"review_status": ["in", ["Pending PE Review", "Pending PM Decision"]]}, "name"))'), "not doc.anant_review_via")
		self.assertIs(t('not (doc.project == "P" and frappe.db.get_value("Project", doc.project, "custom_anant_pe_review_enabled") == 1)'), v1_workflow._DROP)
		self.assertIsNone(t('doc.project == "P" and frappe.db.get_value("Project", doc.project, "custom_anant_pe_review_enabled") == 1'))
		self.assertEqual(t("doc.priority == 'High'"), "doc.priority == 'High'")
		# a task already sent back keeps its reason: passing it on or going back to work needs none
		steps = workflows._with_reason([{"action": "Rework", "stage": "In progress"}, {"action": "Send to Task Owner", "stage": "Changes needed"}], "Changes needed")
		self.assertEqual([x["needs_reason"] for x in steps], [False, False])
		self.assertTrue(workflows._with_reason([{"action": "Reject", "stage": "Changes needed"}], "In review")[0]["needs_reason"])


class TestStepRules(AnantTestCase):
	"""Roles alone are not enough: a task user cannot cancel someone else's task, and people take
	only the steps that are theirs on the task."""

	CANCEL = ("Working", "Cancel Task", "Cancelled", "Anant Team Member")

	def setUp(self):
		frappe.set_user("Administrator")
		wf = frappe.get_doc("Workflow", WF)
		if not [t for t in wf.transitions if (t.state, t.action, t.next_state, t.allowed) == self.CANCEL]:
			wf.append("transitions", dict(zip(("state", "action", "next_state", "allowed"), self.CANCEL, strict=True), allow_self_approval=1))
			wf.save()
		frappe.clear_cache()

	def tearDown(self):
		frappe.set_user("Administrator")
		wf = frappe.get_doc("Workflow", WF)
		wf.transitions = [t for t in wf.transitions if (t.state, t.action, t.next_state, t.allowed) != self.CANCEL]
		wf.save()
		frappe.clear_cache()
		super().tearDown()

	def test_only_owner_or_manager_cancels(self):
		from frappe.model.workflow import apply_workflow

		task = self.make_task(helpers=["helper"])
		task = self.act("owner", task, "Start")
		frappe.set_user(u("helper"))
		self.assertNotIn("Cancel Task", [t["action"] for t in workflows.transitions_for(frappe.get_doc("Task", task.name))])
		self.assertRaises(frappe.PermissionError, apply_workflow, {"doctype": "Task", "name": task.name}, "Cancel Task")
		frappe.set_user(u("owner"))
		self.assertIn("Cancel Task", [t["action"] for t in workflows.transitions_for(frappe.get_doc("Task", task.name))])
		frappe.set_user("Administrator")

	def test_steps_follow_the_task(self):
		from anant.services.step_rules import Rules

		frappe.set_user(u("owner"))
		rules = Rules()
		common = dict(company=None, state="Working", stage="In progress")
		self.assertTrue(rules.allows(**common, to_stage="In review", member=True, owner=False))
		self.assertFalse(rules.allows(**common, to_stage="In review", member=False, owner=False))
		self.assertFalse(rules.allows(**common, to_stage="Done", member=True, owner=True))
		self.assertFalse(rules.allows(company=None, state="Submitted for Review", stage="In review", to_stage="Done", member=True, owner=True))
		frappe.set_user(u("pm"))
		self.assertTrue(Rules().allows(**common, to_stage="Cancelled", member=False, owner=False))
		frappe.set_user("Administrator")


class TestAssignAndHandoverDuties(AnantTestCase):
	def test_without_assign_duty_you_own_what_you_make(self):
		from anant.constants import CAN_ASSIGN
		from anant.services.access import has_access

		self.assertFalse(has_access(CAN_ASSIGN, u("owner")))
		self.assertTrue(has_access(CAN_ASSIGN, u("pm")))
		frappe.set_user(u("owner"))
		task = frappe.get_doc({"doctype": "Task", "subject": "Own task", "exp_end_date": add_days(today(), 3)})
		task.insert(ignore_permissions=True)
		self.assertEqual([(r.user, r.member_role) for r in task.anant_team], [(u("owner"), "Owner")])
		other = frappe.get_doc(
			{"doctype": "Task", "subject": "For someone else", "anant_team": [{"user": u("helper"), "member_role": "Owner", "share": 100}]}
		)
		self.assertRaises(frappe.PermissionError, other.insert, ignore_permissions=True)
		task.append("anant_team", {"user": u("helper"), "member_role": "Contributor", "share": 0})
		self.assertRaises(frappe.PermissionError, task.save, ignore_permissions=True)
		frappe.set_user(u("pm"))
		task.reload()
		task.append("anant_team", {"user": u("helper"), "member_role": "Contributor", "share": 0})
		task.save(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.assertEqual(len(task.anant_team), 2)

	def test_handover_needs_permission_and_carries_instructions_and_files(self):
		from anant.services import requests

		task = self.make_task()
		frappe.set_user(u("owner"))
		self.assertRaises(
			frappe.PermissionError, requests.start_handover, task.name, "Hand over", "Leaving", u("helper")
		)
		frappe.set_user(u("pm"))
		f = frappe.get_doc({"doctype": "File", "file_name": "handover-notes.txt", "content": b"site notes", "is_private": 1}).insert()
		ho = requests.start_handover(
			task.name, "Hand over", "Moving to another site", u("helper"),
			instructions="Panel B is half wired. Talk to the site head.", files=[f.file_url],
		)
		frappe.set_user("Administrator")
		self.assertEqual(ho.instructions, "Panel B is half wired. Talk to the site head.")
		self.assertEqual([r.file for r in requests.handover_files(ho.name)], [f.file_url])
		self.assertEqual(frappe.db.get_value("File", f.name, "attached_to_name"), ho.name)
		frappe.set_user(u("helper"))
		row = next(r for r in requests.pending_for() if r.name == ho.name)
		self.assertEqual(row.files[0].file, f.file_url)
		self.assertTrue(frappe.has_permission("File", "read", frappe.get_doc("File", f.name)))
		frappe.set_user("Administrator")


class TestAuditPermissions(AnantTestCase):
	"""Batch 1 of the audit: permission and access fixes."""

	def test_manager_on_the_task_takes_no_review_step(self):
		from anant.services.step_rules import Rules

		frappe.set_user(u("pm"))
		rules = Rules()
		review = dict(company=None, state="Submitted for Review", stage="In review", to_stage="Done", owner=False)
		self.assertFalse(rules.allows(**review, member=True))
		self.assertTrue(rules.allows(**review, member=False))
		frappe.set_user("Administrator")

	def test_owner_opens_the_fixes_on_a_corrective_action(self):
		from anant.api.task import fix_list

		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qi"))
		checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "2.5"}], finish=True)
		qa = checks.raise_corrective_action(check.doctype, check.name)
		frappe.set_user(u("owner"))
		self.assertEqual(fix_list(qa.name)["rows"][0]["responsible"], u("owner"))
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("DocShare", {"share_doctype": "Quality Action", "share_name": qa.name, "user": u("owner")}))

	def test_service_records_cannot_be_written_directly(self):
		for user, doctype in (
			(u("owner"), "Anant Deadline Extension"),
			(u("owner"), "Anant Handover"),
			(u("owner"), "Anant Collaboration Request"),
			(u("qi"), "Anant Quality Inspection"),
			(u("so"), "Anant Safety Inspection"),
			(u("pm"), "Anant Review Round"),
		):
			frappe.set_user(user)
			self.assertFalse(frappe.has_permission(doctype, "create"), (user, doctype))
			self.assertFalse(frappe.has_permission(doctype, "write"), (user, doctype))
		frappe.set_user("Administrator")

	def test_team_cannot_read_who_checked(self):
		frappe.set_user(u("owner"))
		meta = frappe.get_meta("Anant Quality Inspection")
		self.assertNotIn(1, meta.get_permlevel_access("read"))
		frappe.set_user(u("qi"))
		self.assertIn(1, frappe.get_meta("Anant Quality Inspection").get_permlevel_access("read"))
		frappe.set_user("Administrator")

	def test_certificate_hides_the_inspector_under_blind_audit(self):
		company = _company()
		if not company:
			self.skipTest("needs a company")
		_company_settings(company, hide_inspector_from_team=1)
		try:
			task = self.make_task()
			task.company = company
			task.save()
			check = checks.plan_check(task, "Test panel check")
			checks.open_check(check, u("qi"))
			check.reload()
			frappe.set_user(u("owner"))
			self.assertEqual(checks.anant_inspector_name(check), "Assigned Inspector")
			frappe.set_user(u("pm"))
			self.assertNotEqual(checks.anant_inspector_name(check), "Assigned Inspector")
		finally:
			frappe.set_user("Administrator")
			_company_settings(company, hide_inspector_from_team=0)

	def test_out_of_office_hands_on_everything_including_setup(self):
		from anant.services.access import clear_delegation_cache, has_access

		self.assertNotIn("System Manager", frappe.get_roles(u("so")))
		d = frappe.get_doc(
			{"doctype": "Anant Delegation", "from_user": "Administrator", "to_user": u("so"),
			 "from_date": add_days(today(), -1), "to_date": add_days(today(), 1), "reason": "Test", "active": 1,
			 "status": "Accepted"}
		).insert(ignore_permissions=True)
		try:
			clear_delegation_cache()
			self.assertTrue(has_access(CAN_DECIDE, u("so")))
			self.assertTrue(has_access("setup", u("so")))
			self.assertIn("System Manager", frappe.get_roles(u("so")))
		finally:
			frappe.delete_doc("Anant Delegation", d.name, ignore_permissions=True, force=True)
			clear_delegation_cache()
		frappe.clear_cache(user=u("so"))
		self.assertNotIn("System Manager", frappe.get_roles(u("so")))
		self.assertFalse(has_access("setup", u("so")))

	def test_photo_is_attached_when_readings_are_saved(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qi"))
		f = frappe.get_doc({"doctype": "File", "file_name": "panel-photo.txt", "content": b"img", "is_private": 1}).insert()
		checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "0.4", "photo": f.file_url}])
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("File", f.name, "attached_to_name"), check.name)


class TestAuditStateMachine(AnantTestCase):
	"""Batch 2 of the audit: delegation, reviews and the check state machine."""

	def tearDown(self):
		super().tearDown()
		drop_delegations({"from_user": u("pm")})
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()
		frappe.flags.anant_acting_for = None

	def test_stopped_check_cannot_be_waived(self):
		task = self.make_task()
		sc = checks.plan_check(task, "Test height check")
		checks.open_check(sc, u("so"))
		frappe.set_user(u("sm"))
		checks.stop_work(sc.name, "No edge protection")
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, checks.waive, sc.doctype, sc.name, "Not needed")
		frappe.set_user("Administrator")
		self.assertEqual(checks.stopping_check(task.name), sc.name)

	def test_project_manager_does_not_record(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("pm"))
		self.assertRaises(
			(frappe.ValidationError, frappe.PermissionError),
			checks.save_readings,
			check.doctype,
			check.name,
			[{"idx": 1, "reading": "0.5"}],
			True,
		)

	def test_quality_manager_cannot_add_a_safety_check(self):
		task = self.make_task()
		frappe.set_user(u("qm"))
		self.assertRaises(frappe.PermissionError, checks.add_planned, task.name, "Test height check")

	def test_reading_with_unit_and_text(self):
		row = _reading_row("0.4mm", 0, 1)
		self.assertEqual(_judge(row), "Pass")
		row.reading_value = "1.2 mm (top)"
		self.assertEqual(_judge(row), "Fail")

	def test_templates_are_standard_quality_inspection_templates(self):
		from anant.services import templates

		tpl = frappe.get_doc("Quality Inspection Template", "Test panel check")
		self.assertEqual(tpl.anant_inspection_type, "Quality")
		point = tpl.item_quality_inspection_parameter[0]
		self.assertEqual((point.specification, point.numeric, point.min_value, point.max_value), ("Earth continuity", 1, 0, 1))
		self.assertTrue(frappe.db.exists("Quality Inspection Parameter", "Earth continuity"))
		# a one-sided limit becomes the standard acceptance formula
		row = templates.point_row({"check_point": "Insulation", "answer_type": "Reading", "min_value": 1})
		self.assertEqual((row["formula_based_criteria"], row["acceptance_formula"]), (1, "reading_1 >= 1.0"))
		self.assertEqual(templates.expected_text(frappe._dict(row, anant_unit="megohm")), "At least 1 megohm")

	def test_delegate_approval_moves_the_task(self):
		frappe.set_user(u("pm"))
		from anant.services.access import clear_delegation_cache

		delegate_and_accept(u("so"), add_days(today(), -1), add_days(today(), 3), "Leave")
		clear_delegation_cache()
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		before = workflows.task_state(task)
		frappe.set_user(u("so"))
		reviews.decide(reviews.open_round(task.name), "Approved", "Covering for the PM")
		frappe.set_user("Administrator")
		task.reload()
		after = workflows.task_state(task)
		self.assertNotEqual(before, after)
		self.assertFalse(frappe.flags.anant_acting_for)

	def test_declined_invite_loses_access(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		req = requests.ask_for_help(task.name, u("helper"), "Need a hand", 10)
		frappe.set_user(u("helper"))
		requests.respond_help(req.name, False, "Busy")
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("DocShare", {"share_name": task.name, "user": u("helper")}))

	def test_leaving_closes_assigned_to(self):
		from frappe.desk.form.assign_to import add as assign

		task = self.make_task(helpers=["helper"])
		assign({"doctype": "Task", "name": task.name, "assign_to": [u("helper")]})
		frappe.set_user(u("helper"))
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user(u("pm"))
		requests.decide_handover(ho.name, True)
		frappe.set_user("Administrator")
		self.assertFalse(
			frappe.db.exists(
				"ToDo", {"reference_type": "Task", "reference_name": task.name, "allocated_to": u("helper"), "status": "Open"}
			)
		)
		task.reload()
		self.assertNotIn(u("helper"), [r.user for r in task.anant_team])


class TestAuditPackaging(AnantTestCase):
	"""Batch 3 of the audit: packaging and scheduled jobs."""

	def test_role_profiles_made_in_code(self):
		import anant.hooks

		self.assertFalse(getattr(anant.hooks, "fixtures", None))
		for name in ("Anant Quality Manager", "Anant Safety Manager", "Anant Administrator"):
			self.assertTrue(frappe.db.exists("Role Profile", name))

	def test_activity_indexes(self):
		for name in ("anant_activity_type_reference_doctype_reference_name", "anant_activity_type_user_on"):
			self.assertTrue(frappe.db.has_index("tabAnant Activity", name))

	def test_breach_job_skips_deleted_tasks(self):
		from erpnext.support.doctype.service_level_agreement.service_level_agreement import (
			fail_overdue_agreements,
		)
		from frappe.utils import add_to_date, now_datetime

		from anant.services import sla

		sla.setup_service_levels()
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		rnd = reviews.open_round(task.name)
		late = add_to_date(now_datetime(), days=-10)
		frappe.db.set_value("Anant Review Round", rnd, {"submitted_on": late, "sla_resolution_by": late, "response_by": late})
		frappe.db.delete("Task", task.name)  # an orphan left behind by a direct delete
		fail_overdue_agreements()  # must not fail

	def test_queue_is_empty_without_the_review_permission(self):
		frappe.set_user(u("owner"))
		self.assertEqual(reviews.queue(), [])


CUSTOM_WF = "Anant Test Custom Flow"
CLIENT_ROLE, DIRECTOR_ROLE = "Anant Test Client", "Anant Test Director"


class TestCustomWorkflows(AnantTestCase):
	"""A customer's own workflow: custom reviewer and approver roles without Task write, an
	"Approved" state before Completed, and unusual button names."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for role in (CLIENT_ROLE, DIRECTOR_ROLE):
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
		for email, role in (("anant.client@example.com", CLIENT_ROLE), ("anant.director@example.com", DIRECTOR_ROLE)):
			if not frappe.db.exists("User", email):
				user = frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": email.split("@")[0].split(".")[1].title(),
					 "send_welcome_email": 0, "user_type": "System User"}
				).insert()
				user.add_roles(role)
		states = ["To Do", "Working", "Client Review", "Director Review", "Approved", "Changes Needed", "Completed", "Cancelled"]
		for s in states:
			if not frappe.db.exists("Workflow State", s):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": s}).insert()
		actions = ("Start", "Submit for Review", "Looks Good", "Request Revision", "Approve", "Needs Work",
			"Complete Task", "Resubmit", "Start Over")
		for a in actions:
			if not frappe.db.exists("Workflow Action Master", a):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": a}).insert()
		if not frappe.db.exists("Workflow", CUSTOM_WF):
			tm = "Anant Team Member"

			def t(state, action, nxt, allowed, self_ok=1):
				return {"state": state, "action": action, "next_state": nxt, "allowed": allowed, "allow_self_approval": self_ok}

			frappe.get_doc(
				{
					"doctype": "Workflow",
					"workflow_name": CUSTOM_WF,
					"document_type": "Task",
					"is_active": 0,
					"workflow_state_field": "workflow_state",
					"send_email_alert": 0,
					"states": [{"state": s, "doc_status": "0", "allow_edit": tm} for s in states],
					"transitions": [
						t("To Do", "Start", "Working", tm),
						t("Working", "Submit for Review", "Client Review", tm),
						t("Working", "Start Over", "To Do", tm, 0),
						t("Client Review", "Looks Good", "Director Review", CLIENT_ROLE),
						t("Client Review", "Request Revision", "Director Review", CLIENT_ROLE),
						t("Director Review", "Approve", "Approved", DIRECTOR_ROLE),
						t("Director Review", "Needs Work", "Changes Needed", DIRECTOR_ROLE),
						t("Approved", "Complete Task", "Completed", tm),
						t("Changes Needed", "Resubmit", "Client Review", tm),
					],
				}
			).insert()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		take_all_access(CLIENT_ROLE, DIRECTOR_ROLE)
		super().tearDownClass()

	def rows(self):
		rows = workflows.suggested_rows(CUSTOM_WF)
		for r in rows:
			if r["workflow_state"] == "Approved":
				r["stage"] = "In progress"
			if r["workflow_state"] in ("Client Review", "Director Review"):
				r["stage"], r["open_review"] = "In review", 1
		return rows

	def setUp(self):
		frappe.set_user("Administrator")
		self.wf_map, problems = workflows.save_map(CUSTOM_WF, self.rows(), None, activate=True, changes_actions="")
		self.assertFalse(problems, problems)
		# the administrator gives the review-level roles "Review" in Role Permission Manager
		grant(CAN_REVIEW, CLIENT_ROLE)
		grant(CAN_REVIEW, DIRECTOR_ROLE)
		frappe.clear_cache()

	def tearDown(self):
		super().tearDown()
		workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)
		frappe.local.anant_changes_actions = None
		frappe.clear_cache()

	def test_map_accepts_approved_state(self):
		self.assertIn("Approved", workflows.gated_states(frappe.get_doc("Workflow", CUSTOM_WF), self.wf_map))
		# "Approved" with a step on to "Completed" is suggested as In progress, not Done
		suggested = {r["workflow_state"]: r["stage"] for r in workflows.suggested_rows(CUSTOM_WF)}
		self.assertEqual(suggested["Approved"], "In progress")
		self.assertEqual(suggested["Completed"], "Done")

	def test_custom_roles_without_task_write_take_their_steps(self):
		from anant.api.task import move

		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		self.assertEqual(workflows.task_state(task), "Client Review")
		frappe.set_user("anant.client@example.com")
		self.assertFalse(frappe.has_permission("Task", "write", task.name))
		move(task.name, "Looks Good", "Fine by us")
		frappe.set_user("anant.director@example.com")
		move(task.name, "Approve", "Go ahead")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(workflows.task_state(task), "Approved")
		# the owner closes the approved task
		frappe.set_user(u("owner"))
		move(task.name, "Complete Task")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.anant_stage, "Done")

	def test_unusual_button_names_ask_for_a_reason(self):
		self.assertTrue(workflows.needs_reason("Request Revision", None))
		self.assertFalse(workflows.needs_reason("Needs Work", None))
		workflows.save_map(CUSTOM_WF, self.rows(), None, activate=True, changes_actions="Needs Work")
		self.assertTrue(workflows.needs_reason("Needs Work", None))

	def test_approving_into_an_approved_state_is_an_approval(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		from anant.api.task import move

		frappe.set_user("anant.client@example.com")
		move(task.name, "Looks Good", "Fine by us")
		# the director uses the standard workflow button, not Anant's screens (which needs Task write)
		from frappe.model.workflow import apply_workflow

		from anant.services.activity import forget_notified
		from anant.services.team import share_write

		frappe.set_user("Administrator")
		share_write(task.name, "anant.director@example.com")
		forget_notified()  # the approval comes in its own request
		frappe.set_user("anant.director@example.com")
		apply_workflow({"doctype": "Task", "name": task.name}, "Approve")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(workflows.task_state(task), "Approved")
		rnd = frappe.get_all(
			"Anant Review Round", filters={"task": task.name}, fields=["status"], order_by="round_no desc", limit=1
		)[0]
		self.assertEqual(rnd.status, "Approved")
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{"for_user": u("owner"), "document_name": task.name, "subject": ["like", "%can now be completed%"]},
			)
		)

	def test_workflow_builder_changes_are_read_at_once(self):
		"""Anant keeps no copy of the workflow: a change made in the Workflow builder is what
		Anant uses next."""
		workflows.save_map(CUSTOM_WF, self.rows(), None, activate=True, changes_actions="Needs Work")
		self.assertTrue(workflows.needs_reason("Needs Work", None))
		wf = frappe.get_doc("Workflow", CUSTOM_WF)
		for t in wf.transitions:
			if t.action == "Needs Work":
				t.anant_reason = ""
		for st in wf.states:
			if st.state == "Approved":
				st.anant_meaning = "Done"
		wf.save()
		self.assertFalse(workflows.needs_reason("Needs Work", None))
		row = next(r for r in workflows.get_map(None, CUSTOM_WF).states if r.workflow_state == "Approved")
		self.assertEqual(row.stage, "Done")
		self.assertFalse(frappe.db.exists("DocType", "Anant Workflow Map"))

	def test_saving_a_live_map_with_problems_returns_them(self):
		rows = [r for r in self.rows() if r["workflow_state"] != "Approved"]
		_probe, problems = workflows.save_map(CUSTOM_WF, rows, None)
		self.assertTrue(any("Approved" in p for p in problems))
		# nothing was written onto the workflow
		saved = {r.workflow_state: r.stage for r in workflows.build_map(CUSTOM_WF).states}
		self.assertEqual(saved["Approved"], "In progress")


class TestSafetyFollowUp(AnantTestCase):
	"""Safety fixes: checks added during review open at once, follow-up on the task, certificate."""

	def test_check_added_in_review_opens_at_once(self):
		# a workflow with no checks step of its own: checks run while the task is in review
		rows = workflows.suggested_rows(WF)
		for r in rows:
			r["checks_must_pass"] = 0
		workflows.save_map(WF, rows, None, activate=True)
		frappe.clear_cache()
		try:
			task = self.make_task()
			task = self.act("owner", task, "Start")
			task = self.act("owner", task, "Submit for Review")
			frappe.set_user(u("sm"))
			check = checks.add_planned(task.name, "Test height check")
			self.assertEqual(frappe.db.get_value(check.doctype, check.name, "status"), "Open")
			self.assertTrue(frappe.db.get_all("Quality Inspection Reading", filters={"parent": check.name}))
		finally:
			frappe.set_user("Administrator")
			workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)
			frappe.clear_cache()

	def test_failed_check_follow_up_on_the_task(self):
		from anant.api import task as task_api

		task = self.make_task()
		sc = checks.plan_check(task, "Test height check")
		checks.open_check(sc, u("so"))
		frappe.set_user(u("so"))
		checks.save_readings(sc.doctype, sc.name, [{"idx": 1, "reading": "Not safe"}], finish=True)
		row = next(c for c in task_api.panel(task.name)["checks"] if c.name == sc.name)
		self.assertEqual(row.status, "Failed")
		self.assertTrue(row.can_recheck)
		self.assertTrue(row.can_raise_action)
		self.assertTrue(row.can_stop)
		checks.create_recheck(sc.doctype, sc.name)
		row = next(c for c in task_api.panel(task.name)["checks"] if c.name == sc.name)
		self.assertFalse(row.can_recheck)  # a re-check is already open
		self.assertTrue(row.can_raise_action)  # a corrective action can still be raised
		# someone on the task gets no follow-up buttons
		frappe.set_user(u("owner"))
		row = next(c for c in task_api.panel(task.name)["checks"] if c.name == sc.name)
		self.assertFalse(row.can_recheck or row.can_raise_action or row.can_stop or row.can_record)

	def test_postponed_check_can_still_be_recorded(self):
		from anant.api import task as task_api

		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.set_user(u("qi"))
		checks.postpone(check.doctype, check.name, add_days(today(), 2), "Rain")
		row = next(c for c in task_api.panel(task.name)["checks"] if c.name == check.name)
		self.assertTrue(row.can_record)

	def test_safety_certificate_shows_severity_and_stop(self):
		html = frappe.db.get_value("Print Format", "Anant Safety Certificate", "html")
		self.assertIn("r.severity", html)
		self.assertIn("stop_work_reason", html)


GATE_WF = "Anant Test Changes Gate"


def _other_company():
	"""A second company for delegation tests (None when the site has no company yet)."""
	name = "Anant Test Other Co"
	first = frappe.db.get_value("Company", {"name": ["!=", name]}, "name")
	if not first:
		return None, None
	if not frappe.db.exists("Company", name):
		currency, country = frappe.db.get_value("Company", first, ["default_currency", "country"])
		frappe.get_doc(
			{"doctype": "Company", "company_name": name, "abbr": "ATOC", "default_currency": currency, "country": country}
		).insert()
	return first, name


class TestAuditFollowUp(AnantTestCase):
	"""PR 17: review follow-up fixes."""

	def tearDown(self):
		super().tearDown()
		drop_delegations({"from_user": u("sm")})
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()
		frappe.flags.anant_acting_for = None

	def test_changes_needed_is_never_gated(self):
		for st in ("To Do", "Working", "Under Review", "Changes Needed", "Completed"):
			if not frappe.db.exists("Workflow State", st):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": st}).insert()
		for a in ("Start", "Submit for Review", "Approve", "Request Amendment", "Close Anyway"):
			if not frappe.db.exists("Workflow Action Master", a):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": a}).insert()
		if not frappe.db.exists("Workflow", GATE_WF):
			tm = "Anant Team Member"

			def t(state, action, nxt):
				return {"state": state, "action": action, "next_state": nxt, "allowed": tm, "allow_self_approval": 1}

			frappe.get_doc(
				{
					"doctype": "Workflow",
					"workflow_name": GATE_WF,
					"document_type": "Task",
					"is_active": 0,
					"workflow_state_field": "workflow_state",
					"send_email_alert": 0,
					"states": [
						{"state": st, "doc_status": "0", "allow_edit": tm}
						for st in ("To Do", "Working", "Under Review", "Changes Needed", "Completed")
					],
					"transitions": [
						t("To Do", "Start", "Working"),
						t("Working", "Submit for Review", "Under Review"),
						t("Under Review", "Approve", "Completed"),
						t("Under Review", "Request Amendment", "Changes Needed"),
						t("Changes Needed", "Close Anyway", "Completed"),
					],
				}
			).insert()
		stages = {
			"To Do": "Not started",
			"Working": "In progress",
			"Under Review": "In review",
			"Changes Needed": "Changes needed",
			"Completed": "Done",
		}
		wf_map = workflows.build_map(
			GATE_WF,
			[
				{"workflow_state": st, "stage": stage, "open_review": int(st == "Under Review")}
				for st, stage in stages.items()
			],
		)
		wf = frappe.get_doc("Workflow", GATE_WF)
		self.assertEqual(workflows.gated_states(wf, wf_map), {"Under Review"})

	def test_certificate_says_lifted_once_passed(self):
		import re

		task = self.make_task()
		check = checks.plan_check(task, "Test height check")
		check.stop_work, check.stop_work_reason = 1, "Loose harness"
		html = frappe.db.get_value("Print Format", "Anant Safety Certificate", "html")

		def stop_line(status):
			check.status = status
			out = frappe.render_template(html, {"doc": check})
			return re.search(r'<p class="([^"]*)"><b>Work stopped:</b>(.*?)</p>', out, re.S).groups()

		cls, text = stop_line("Failed")
		self.assertIn("anant-cert-fail", cls)
		self.assertNotIn("lifted", text)
		for status in ("Passed", "Re-inspected"):
			cls, text = stop_line(status)
			self.assertNotIn("anant-cert-fail", cls)
			self.assertIn("lifted", text)

	def _file(self, user, content, attach_to=None):
		frappe.set_user(user)
		doc = {"doctype": "File", "file_name": "photo.txt", "content": content, "is_private": 1}
		if attach_to:
			doc.update({"attached_to_doctype": attach_to.doctype, "attached_to_name": attach_to.name})
		f = frappe.get_doc(doc).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		return f

	def test_check_photo_must_be_your_own_upload(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.ValidationError, checks._attach_photo, check, "https://example.com/x.jpg")
		# the same file already attached elsewhere: the inspector's own unattached row is used
		content = f"photo {frappe.generate_hash()}".encode()
		other = self._file("Administrator", content, attach_to=task)
		mine = self._file(u("qi"), content)
		self.assertEqual(other.file_url, mine.file_url)
		frappe.set_user(u("qi"))
		checks._attach_photo(check, mine.file_url)
		self.assertEqual(frappe.db.get_value("File", mine.name, "attached_to_name"), check.name)
		self.assertEqual(frappe.db.get_value("File", other.name, "attached_to_name"), task.name)
		checks._attach_photo(check, mine.file_url)  # already attached: nothing to do
		# someone else's upload cannot be taken
		theirs = self._file(u("so"), f"photo {frappe.generate_hash()}".encode())
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.ValidationError, checks._attach_photo, check, theirs.file_url)
		self.assertFalse(frappe.db.get_value("File", theirs.name, "attached_to_name"))

	def test_planned_checks_follow_delegation_company(self):
		from anant.services.access import clear_delegation_cache

		company_a, company_b = _other_company()
		if not company_a:
			self.skipTest("needs a company")
		frappe.set_user(u("sm"))
		delegate_and_accept(u("reviewer"), add_days(today(), -1), add_days(today(), 3), "Leave", company_b)
		clear_delegation_cache()
		task = self.make_task()
		frappe.db.set_value("Task", task.name, "company", company_a)
		planned = checks.plan_check(task.reload(), "Test height check")
		frappe.set_user(u("reviewer"))
		self.assertRaises(frappe.PermissionError, checks.add_planned, task.name, "Test height check")
		self.assertRaises(frappe.PermissionError, checks.open_planned, planned.doctype, planned.name)
		self.assertRaises(frappe.PermissionError, checks.remove_planned, planned.doctype, planned.name)
		self.assertIsNone(frappe.flags.anant_acting_for)
		# covered for the other company: allowed, and the acting-for mark is cleared afterwards
		frappe.set_user("Administrator")
		frappe.db.set_value("Task", task.name, "company", company_b)
		frappe.set_user(u("reviewer"))
		checks.remove_planned(planned.doctype, planned.name)
		self.assertIsNone(frappe.flags.anant_acting_for)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(planned.doctype, planned.name, "status"), "Cancelled")

	def test_owner_keeps_todo_when_they_cannot_leave(self):
		from frappe.desk.form.assign_to import add as assign

		from anant.services import team

		task = self.make_task()
		assign({"doctype": "Task", "name": task.name, "assign_to": [u("owner")]})
		task.reload()
		self.assertRaises(frappe.ValidationError, team.remove_member, task, u("owner"))
		self.assertTrue(
			frappe.db.exists(
				"ToDo", {"reference_type": "Task", "reference_name": task.name, "allocated_to": u("owner"), "status": "Open"}
			)
		)


NATIVE_A, NATIVE_B, NATIVE_BROKEN = "Anant Test Native A", "Anant Test Native B", "Anant Test Native Broken"
SITE_LEAD, DEPT_HEAD = "Site Lead", "Department Head"


def _switch(workflow, moves=None, default="Working"):
	"""Enable a workflow the way Anant Settings does, sending open tasks in states it does not have
	to `default` unless `moves` says otherwise."""
	pv = workflows.switch_preview(workflow)
	mapping = {c["state"]: (moves or {}).get(c["state"], default) for c in pv["conflicts"]}
	return workflows.enable_workflow(workflow, mapping)


class TestNativeWorkflows(AnantTestCase):
	"""Any number of the company's own workflows: their states, colours and roles shown as
	they are, switching between them, and custom approver roles that need no Anant duty."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for role in (SITE_LEAD, DEPT_HEAD):
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
		for email, role in (("anant.sitelead@example.com", SITE_LEAD), ("anant.depthead@example.com", DEPT_HEAD)):
			if not frappe.db.exists("User", email):
				frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": email.split("@")[0].split(".")[1].title(),
					 "send_welcome_email": 0, "user_type": "System User"}
				).insert().add_roles(role)
		states = ["To Do", "Working", "Site Lead Review", "Department Head Review", "Approved", "Changes Needed",
			"Completed", "Cancelled", "Engineer Check", "Director Sign-off", "Done", "On Hold", "Archived"]
		for st in states:
			if not frappe.db.exists("Workflow State", st):
				frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": st}).insert()
		frappe.db.set_value("Workflow State", "Site Lead Review", "style", "Info")
		for a in ("Start", "Submit for Review", "Recommend", "Request Changes", "Approve", "Send Back", "Close", "Resubmit",
			"Cancel Task", "Pass", "Sign Off", "Finish Now", "Hold", "Restore"):
			if not frappe.db.exists("Workflow Action Master", a):
				frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": a}).insert()
		tm, pm = "Anant Team Member", "Anant Project Manager"

		def t(state, action, nxt, allowed, self_ok=1, condition=None):
			return {"state": state, "action": action, "next_state": nxt, "allowed": allowed,
				"allow_self_approval": self_ok, "condition": condition}

		flows = {
			NATIVE_A: (
				["To Do", "Working", "Site Lead Review", "Department Head Review", "Approved", "Changes Needed", "Completed", "Cancelled"],
				[
					t("To Do", "Start", "Working", tm),
					t("Working", "Submit for Review", "Site Lead Review", tm),
					t("Site Lead Review", "Recommend", "Department Head Review", SITE_LEAD),
					t("Site Lead Review", "Request Changes", "Changes Needed", SITE_LEAD),
					t("Department Head Review", "Approve", "Approved", DEPT_HEAD),
					t("Department Head Review", "Send Back", "Changes Needed", DEPT_HEAD),
					t("Approved", "Close", "Completed", tm),
					t("Changes Needed", "Resubmit", "Site Lead Review", tm),
					t("Working", "Cancel Task", "Cancelled", pm),
				],
			),
			NATIVE_B: (
				["To Do", "Working", "Engineer Check", "Director Sign-off", "Done", "Cancelled", "On Hold", "Archived"],
				[
					t("To Do", "Start", "Working", tm, self_ok=0),
					t("Working", "Submit for Review", "Engineer Check", tm),
					t("Engineer Check", "Pass", "Director Sign-off", SITE_LEAD),
					t("Director Sign-off", "Sign Off", "Done", DEPT_HEAD),
					t("Working", "Finish Now", "Done", tm),
					t("Working", "Hold", "On Hold", tm),
					t("Archived", "Restore", "Working", tm),
					t("Working", "Cancel Task", "Cancelled", pm),
				],
			),
			NATIVE_BROKEN: (
				["To Do", "Working", "Completed"],
				[
					t("To Do", "Start", "Working", tm),
					t("Working", "Close", "Completed", tm, condition='frappe.db.get_value("Anant No Such Doctype", doc.name, "name")'),
				],
			),
		}
		for name, (sts, trs) in flows.items():
			if frappe.db.exists("Workflow", name):
				continue
			frappe.get_doc(
				{
					"doctype": "Workflow",
					"workflow_name": name,
					"document_type": "Task",
					"is_active": 0,
					"workflow_state_field": "workflow_state",
					"send_email_alert": 0,
					"states": [{"state": s, "doc_status": "0", "allow_edit": tm} for s in sts],
					"transitions": trs,
				}
			).insert()
		clear_meanings(NATIVE_A, NATIVE_B, NATIVE_BROKEN)
		frappe.clear_cache()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		drop_delegations({"from_user": "anant.depthead@example.com"})
		_switch(WF)
		take_all_access(SITE_LEAD, DEPT_HEAD)
		clear_meanings(NATIVE_A, NATIVE_B, NATIVE_BROKEN)
		frappe.clear_cache()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		if workflows.active_workflow() != NATIVE_A:
			_switch(NATIVE_A)
		frappe.clear_cache()
		workflows.clear_meta_cache()

	def tearDown(self):
		super().tearDown()
		from anant.services.access import clear_delegation_cache

		drop_delegations({"from_user": "anant.depthead@example.com"})
		clear_delegation_cache()

	def submitted(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		return self.act("owner", task, "Submit for Review")

	def test_settings_show_live_states_and_roles(self):
		from anant.api import settings

		clear_meanings(NATIVE_B)
		state = settings.workflow_state()
		wf = next(w for w in state["workflows"] if w.name == NATIVE_B)
		self.assertFalse(wf.loaded)
		self.assertEqual([s["name"] for s in wf.states], ["To Do", "Working", "Engineer Check", "Director Sign-off", "Done", "Cancelled", "On Hold", "Archived"])
		roles = {s["name"]: s["roles"] for s in wf.states}
		self.assertEqual(roles["Engineer Check"], [SITE_LEAD])
		self.assertEqual(roles["Director Sign-off"], [DEPT_HEAD])
		a = next(w for w in state["workflows"] if w.name == NATIVE_A)
		meta = {s["name"]: s for s in a.states}
		self.assertEqual(meta["Site Lead Review"]["color"], "purple")  # the state's own style (Info)
		self.assertTrue(meta["Changes Needed"]["is_rework"])
		self.assertTrue(meta["Completed"]["is_closed"])
		self.assertFalse(meta["Approved"]["is_closed"])  # a hop on to Completed
		self.assertEqual(meta["Department Head Review"]["roles"], [DEPT_HEAD])

	def test_broken_steps_block_and_nothing_else_does(self):
		wf_map = workflows._map_for_switch(NATIVE_B)
		self.assertFalse(workflows.check_map_fatal(wf_map))
		self.assertNotIn("flaws", workflows.switch_preview(NATIVE_B))
		self.assertTrue(workflows.check_map_fatal(workflows._map_for_switch(NATIVE_BROKEN)))
		self.assertRaises(frappe.ValidationError, workflows.enable_workflow, NATIVE_BROKEN, None, None)
		self.assertEqual(workflows.active_workflow(), NATIVE_A)
		# a stuck or unreachable state does not stop a workflow: B is enabled, then A again
		res = _switch(NATIVE_B)
		self.assertEqual(workflows.active_workflow(), NATIVE_B)
		self.assertEqual(res["status"], "Active")
		_switch(NATIVE_A)

	def test_custom_roles_review_and_approve_without_anant_duty(self):
		from anant.api import home

		task = self.submitted()
		self.assertEqual(task.workflow_state, "Site Lead Review")
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.sitelead@example.com")
		levels.act(rnd, "Recommend", "Looks fine")
		frappe.set_user("anant.depthead@example.com")
		self.assertFalse(has_access(CAN_DECIDE))
		self.assertRaises(frappe.PermissionError, home.team_board)
		row = next(r for r in reviews.queue() if r.task == task.name)
		self.assertEqual(row.current_roles, [DEPT_HEAD])
		self.assertTrue(row.needs_my_action)
		self.assertIn("Approve", [a["action"] for a in row.actions])
		levels.act(rnd, "Approve", "Go ahead")
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(task.workflow_state, "Approved")
		steps = frappe.get_doc("Anant Review Round", rnd).steps
		self.assertEqual([s.role for s in steps], [SITE_LEAD, DEPT_HEAD])
		self.assertEqual(frappe.db.get_value("Anant Review Round", rnd, "status"), "Approved")
		# someone without the workflow role is told which role takes the step
		task2 = self.submitted()
		frappe.set_user("anant.depthead@example.com")
		self.assertRaises(frappe.PermissionError, levels.act, reviews.open_round(task2.name), "Recommend", "")

	def test_delegate_for_a_custom_approver_role(self):
		from anant.services.access import clear_delegation_cache

		task = self.submitted()
		rnd = reviews.open_round(task.name)
		frappe.set_user("anant.sitelead@example.com")
		levels.act(rnd, "Recommend", "")
		self.assertTrue(levels.approves_at_a_level("anant.depthead@example.com"))
		frappe.set_user("anant.depthead@example.com")
		delegate_and_accept(u("reviewer"), add_days(today(), -1), add_days(today(), 3), "Leave")
		clear_delegation_cache()
		frappe.set_user(u("reviewer"))
		row = next(r for r in reviews.queue() if r.task == task.name)
		self.assertEqual(row.acting_for, "anant.depthead@example.com")
		levels.act(rnd, "Approve", "Covering")
		frappe.set_user("Administrator")
		step = frappe.get_doc("Anant Review Round", rnd).steps[-1]
		self.assertEqual((step.by_user, step.acting_for, step.role), (u("reviewer"), "anant.depthead@example.com", DEPT_HEAD))

	def test_screens_show_native_states(self):
		from anant.api import home
		from anant.api import task as task_api

		task = self.submitted()
		frappe.set_user(u("owner"))
		mw = home.my_work()
		self.assertEqual([s["name"] for s in mw["states"]][:3], ["To Do", "Working", "Site Lead Review"])
		self.assertIn(task.name, [t.name for t in mw["by_state"]["Site Lead Review"]])
		panel = task_api.panel(task.name)
		self.assertEqual(panel["display_state"], "Site Lead Review")
		self.assertTrue(panel["states"])
		frappe.set_user(u("pm"))
		tb = home.team_board()
		self.assertNotIn("Cancelled", tb["by_state"])
		self.assertIn(task.name, [t.name for t in tb["by_state"]["Site Lead Review"]])
		rep = home.reports()
		self.assertEqual(list(rep["state_counts"])[:4], ["To Do", "Working", "Site Lead Review", "Department Head Review"])
		self.assertGreaterEqual(rep["state_counts"]["Site Lead Review"], 1)
		self.assertIn("Working", rep["state_cycle_time"])
		frappe.set_user("Administrator")
		act = frappe.get_all("Anant Activity", filters={"task": task.name, "workflow_state": "Site Lead Review"}, fields=["from_workflow_state"])
		self.assertEqual(act[0].from_workflow_state, "Working")

	def test_switching_moves_open_tasks(self):
		task = self.submitted()
		pv = workflows.switch_preview(NATIVE_B)
		self.assertIn("Site Lead Review", [c["state"] for c in pv["conflicts"]])
		self.assertIn("Working", pv["target_states"])
		res = _switch(NATIVE_B, {"Site Lead Review": "Engineer Check"})
		self.assertGreaterEqual(res["migrated"], 1)
		task.reload()
		self.assertEqual(task.workflow_state, "Engineer Check")
		board = frappe.get_doc("Kanban Board", "Anant Stages")
		self.assertEqual([c.column_name for c in board.columns], [s.state for s in frappe.get_doc("Workflow", NATIVE_B).states])
		self.assertEqual(next(c for c in board.columns if c.column_name == "Cancelled").status, "Archived")
		# no task is left in a state the new workflow does not have
		left = frappe.get_all("Task", filters={**workflows.OPEN_TASK_FILTERS, "workflow_state": ["not in", pv["target_states"]]}, pluck="name")
		self.assertFalse(left)
		_switch(NATIVE_A)


class TestNativeUpgrade(AnantTestCase):
	def test_rework_states_are_changes_needed(self):
		self.assertEqual(workflows.derive_stage(frappe._dict(is_rework=1)), "Changes needed")


class TestSecurityFollowUp(AnantTestCase):
	"""Review of 10 Dec 2026: protected task fields, row-level access, company-scoped delegations."""

	def tearDown(self):
		super().tearDown()
		drop_delegations({"from_user": u("pm")})
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()

	def test_task_users_cannot_change_protected_fields(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		doc = frappe.get_doc("Task", task.name)
		doc.exp_end_date = add_days(today(), 30)
		self.assertRaises(frappe.PermissionError, doc.save)
		doc = frappe.get_doc("Task", task.name)
		doc.anant_checks_required = 1
		self.assertRaises(frappe.PermissionError, doc.save)
		doc = frappe.get_doc("Task", task.name)
		doc.anant_rework_count = 5
		self.assertRaises(frappe.PermissionError, doc.save)
		# an unchanged save (the form sends dates as text) still works
		doc = frappe.get_doc("Task", task.name)
		doc.exp_end_date = str(doc.exp_end_date)
		doc.description = "Notes"
		doc.save()

	def test_project_manager_may_change_the_due_date(self):
		task = self.make_task()
		frappe.set_user(u("pm"))
		doc = frappe.get_doc("Task", task.name)
		doc.exp_end_date = add_days(today(), 30)
		doc.save(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.assertEqual(getdate(frappe.db.get_value("Task", task.name, "exp_end_date")), getdate(add_days(today(), 30)))

	def test_site_can_protect_its_own_fields(self):
		frappe.db.set_single_value("Anant Settings", "protected_task_fields", "description")
		frappe.clear_cache(doctype="Anant Settings")
		try:
			task = self.make_task()
			frappe.set_user(u("owner"))
			doc = frappe.get_doc("Task", task.name)
			doc.description = "Changed by the owner"
			self.assertRaises(frappe.PermissionError, doc.save)
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value("Anant Settings", "protected_task_fields", None)
			frappe.clear_cache(doctype="Anant Settings")

	def test_requests_are_visible_only_to_their_task(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		ext = requests.request_extension(task.name, add_days(today(), 10), "Late delivery")
		frappe.set_user("Administrator")
		self.assertTrue(frappe.has_permission("Anant Deadline Extension", "read", doc=ext, user=u("owner")))
		self.assertFalse(frappe.has_permission("Anant Deadline Extension", "read", doc=ext, user=u("helper")))
		self.assertTrue(frappe.has_permission("Anant Deadline Extension", "read", doc=ext, user=u("pm")))
		frappe.set_user(u("helper"))
		self.assertFalse(frappe.get_list("Anant Deadline Extension", filters={"name": ext.name}, pluck="name"))

	def test_delegated_duties_stay_in_their_company(self):
		first, other = _other_company()
		if not first:
			self.skipTest("needs a company")
		frappe.set_user("Administrator")
		frappe.get_doc(
			{
				"doctype": "Anant Delegation",
				"from_user": u("pm"),
				"to_user": u("helper"),
				"from_date": add_days(today(), -1),
				"to_date": add_days(today(), 2),
				"company": first,
				"active": 1,
				"status": "Accepted",
			}
		).insert()
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()
		self.assertTrue(has_access(CAN_DECIDE, u("helper"), company=first))
		self.assertFalse(has_access(CAN_DECIDE, u("helper"), company=other))

	def test_expression_values_are_not_written_as_text(self):
		wf = frappe.get_doc("Workflow", WF)
		row = wf.states[1]
		old = (row.update_field, row.update_value, row.get("evaluate_as_expression"))
		frappe.db.set_value(
			"Workflow Document State",
			row.name,
			{"update_field": "description", "update_value": "doc.subject", "evaluate_as_expression": 1},
		)
		frappe.clear_cache(doctype="Workflow")
		frappe.clear_document_cache("Workflow", WF)
		try:
			self.assertNotIn("description", workflows.state_update_values(row.state))
			task = self.make_task()
			self.assertEqual(workflows.state_update_values(row.state, task).get("description"), task.subject)
		finally:
			frappe.db.set_value(
				"Workflow Document State",
				row.name,
				{"update_field": old[0], "update_value": old[1], "evaluate_as_expression": old[2] or 0},
			)
			frappe.clear_document_cache("Workflow", WF)


class TestMeaningsOnWorkflow(AnantTestCase):
	"""Patch 2: what each state and step means lives on the standard workflow."""

	def _state(self, wf, name):
		return next(s for s in wf.states if s.state == name)

	def tearDown(self):
		frappe.set_user("Administrator")
		workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)
		frappe.local.anant_reason_overrides = None
		super().tearDown()

	def test_saving_a_map_writes_meanings_onto_the_workflow(self):
		if not workflows.meanings_supported():
			self.skipTest("custom fields not installed")
		wf = frappe.get_doc("Workflow", WF)
		self.assertEqual(self._state(wf, "Completed").anant_meaning, "Done")
		self.assertEqual(self._state(wf, "Cancelled").anant_meaning, "Cancelled")
		self.assertEqual(self._state(wf, "Changes Needed").anant_meaning, "Changes needed")
		self.assertIn(self._state(wf, "Submitted for Review").anant_meaning, ("Review", "Final decision"))
		self.assertEqual(self._state(wf, "Inspection Pending").anant_meaning, "Inspections")

	def test_map_rows_come_from_the_workflow(self):
		if not workflows.meanings_supported():
			self.skipTest("custom fields not installed")
		wf = frappe.get_doc("Workflow", WF)
		working = self._state(wf, "Working")
		frappe.db.set_value("Workflow Document State", working.name, "anant_meaning", "Inspections")
		frappe.clear_document_cache("Workflow", WF)
		rows = {r["workflow_state"]: r for r in workflows.workflow_rows(WF)}
		self.assertEqual(rows["Working"]["checks_must_pass"], 1)
		self.assertEqual(rows["Completed"]["is_closed"], 1)
		# a state with no meaning is not guessed: the map reports it as not set up
		frappe.db.set_value("Workflow Document State", working.name, "anant_meaning", None)
		frappe.clear_document_cache("Workflow", WF)
		self.assertNotIn("Working", {r["workflow_state"] for r in workflows.workflow_rows(WF)})

	def test_editing_the_workflow_in_the_builder_updates_the_map(self):
		if not workflows.meanings_supported():
			self.skipTest("custom fields not installed")
		wf = frappe.get_doc("Workflow", WF)
		self._state(wf, "Working").anant_notify_manager = 1
		wf.save()
		frappe.clear_cache()
		wf_map = workflows.get_map(None)
		row = next(r for r in wf_map.states if r.workflow_state == "Working")
		self.assertEqual(row.notify_manager, 1)
		self.assertEqual(wf_map.status, "Active")
		self.assertFalse(frappe.db.exists("DocType", "Anant Workflow Map"))

	def test_a_state_left_without_a_meaning_flags_the_map(self):
		if not workflows.meanings_supported():
			self.skipTest("custom fields not installed")
		wf = frappe.get_doc("Workflow", WF)
		self._state(wf, "Working").anant_meaning = None
		wf.save()
		from anant.api.settings import workflow_state

		self.assertIn(WF, workflow_state()["needs_review"])

	def test_step_reason_set_in_the_builder_comes_first(self):
		if not frappe.get_meta("Workflow Transition").has_field("anant_reason"):
			self.skipTest("custom fields not installed")
		self.assertFalse(workflows.needs_reason("Start", None))
		self.assertTrue(workflows.needs_reason("Send Back", None))
		wf = frappe.get_doc("Workflow", WF)
		for t in wf.transitions:
			if t.action == "Start":
				frappe.db.set_value("Workflow Transition", t.name, "anant_reason", workflows.REASON_YES)
			if t.action == "Send Back":
				frappe.db.set_value("Workflow Transition", t.name, "anant_reason", workflows.REASON_NO)
		frappe.clear_document_cache("Workflow", WF)
		frappe.local.anant_reason_overrides = None
		try:
			self.assertTrue(workflows.needs_reason("Start", None))
			self.assertFalse(workflows.needs_reason("Send Back", None))
			# going into a changes-needed state always needs the reason
			self.assertTrue(workflows.needs_reason("Send Back", "Changes needed"))
		finally:
			for t in wf.transitions:
				if t.action in ("Start", "Send Back"):
					frappe.db.set_value("Workflow Transition", t.name, "anant_reason", None)
			frappe.clear_document_cache("Workflow", WF)

	def test_templates_are_flagged_not_named(self):
		if not frappe.get_meta("Workflow").has_field("anant_template"):
			self.skipTest("custom fields not installed")
		from anant.install import mark_workflow_templates

		mark_workflow_templates()
		rows = {r.name: r for r in workflows.task_workflows()}
		self.assertEqual(rows[WF].is_template, 1)


class TestSetupScreen(AnantTestCase):
	"""Patch 3: what the Workflows tab of Anant Settings and the task tabs read."""

	def test_states_follow_the_flow_with_their_meanings(self):
		meta = {m["name"]: m for m in workflows.states_meta(None, WF)}
		self.assertEqual(meta["To Do"]["flow_index"], 0)
		self.assertLess(meta["Inspection Pending"]["flow_index"], meta["Completed"]["flow_index"])
		self.assertTrue(all(m["reachable"] for m in meta.values()))
		self.assertEqual(meta["Completed"]["meaning"], "Done")
		self.assertEqual(meta["Cancelled"]["meaning"], "Cancelled")
		self.assertIn("Working", meta["To Do"]["leads_to"])

	def test_unreachable_states_are_marked(self):
		wf = frappe._dict(
			states=[frappe._dict(state=s) for s in ("Open", "Done", "Template")],
			transitions=[frappe._dict(state="Open", next_state="Done")],
		)
		flow = workflows.flow_order(wf)
		self.assertEqual(flow["Open"], (0, True))
		self.assertFalse(flow["Template"][1])
		self.assertGreater(flow["Template"][0], flow["Done"][0])

	def test_copy_of_a_template_is_the_customers_own(self):
		"""Duplicate in the Workflow form makes the customer's own copy, not another template."""
		name = f"Our flow {frappe.generate_hash(length=5)}"
		try:
			copy = frappe.copy_doc(frappe.get_doc("Workflow", WF), ignore_no_copy=False)
			copy.workflow_name = name
			copy.is_active = 0
			copy.insert()
			if frappe.get_meta("Workflow").has_field("anant_template"):
				self.assertFalse(copy.get("anant_template"))
			self.assertEqual([s.state for s in copy.states], [s.state for s in frappe.get_doc("Workflow", WF).states])
		finally:
			if frappe.db.exists("Workflow", name):
				frappe.delete_doc("Workflow", name, force=True)


def _notes(user, doc_name):
	"""Bell notifications a user got about one record."""
	return frappe.get_all(
		"Notification Log",
		filters={"for_user": user, "document_name": doc_name},
		fields=["subject", "link", "document_type"],
		order_by="creation asc",
	)


class TestShareGoesBack(AnantTestCase):
	"""A collaborator who leaves gives their share back to the person who gave it to them."""

	def _join(self, by, who, share, task):
		frappe.set_user(u(by))
		req = requests.ask_for_help(task.name, u(who), "Need a hand", share)
		frappe.set_user(u(who))
		requests.respond_help(req.name, True)
		frappe.set_user("Administrator")
		task.reload()
		return req

	def _leave(self, who, task):
		frappe.set_user(u(who))
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		if ho.status == "Waiting for approval":
			frappe.set_user(u("pm"))
			requests.decide_handover(ho.name, True)
		frappe.set_user("Administrator")
		task.reload()
		return ho

	def test_share_goes_back_to_the_giver(self):
		# the testing_task18 chain: owner -> helper 10%, helper -> so 5%, then so leaves
		task = self.make_task()
		self._join("owner", "helper", 10, task)
		self._join("helper", "so", 5, task)
		row = next(r for r in task.anant_team if r.user == u("so"))
		self.assertEqual(row.share_from, u("helper"))
		self.assertEqual({r.user: r.share for r in task.anant_team}, {u("owner"): 90, u("helper"): 5, u("so"): 5})
		self._leave("so", task)
		self.assertEqual({r.user: r.share for r in task.anant_team}, {u("owner"): 90, u("helper"): 10})
		summary = frappe.get_all(
			"Anant Activity", filters={"task": task.name, "activity_type": "Leave task"}, pluck="summary", order_by="creation desc"
		)[0]
		self.assertIn("reverted to", summary)

	def test_share_goes_to_whoever_took_over_from_a_giver_who_left(self):
		task = self.make_task()
		self._join("owner", "helper", 10, task)
		self._join("helper", "so", 5, task)
		self._leave("helper", task)  # helper's 5% goes back to the owner, who now stands behind so's share
		self.assertEqual(next(r for r in task.anant_team if r.user == u("so")).share_from, u("owner"))
		self._leave("so", task)
		self.assertEqual({r.user: r.share for r in task.anant_team}, {u("owner"): 100})

	def test_a_replacement_stands_behind_the_shares_the_leaver_gave(self):
		task = self.make_task()
		self._join("owner", "helper", 10, task)
		self._join("helper", "so", 5, task)
		frappe.set_user(u("pm"))
		ho = requests.start_handover(task.name, "Hand over", "Moving site", to_user=u("qi"), from_user=u("helper"))
		frappe.set_user(u("qi"))
		requests.respond_handover(ho.name, True)
		frappe.set_user("Administrator")
		task.reload()
		rows = {r.user: r for r in task.anant_team}
		self.assertNotIn(u("helper"), rows)
		self.assertEqual((rows[u("qi")].share, rows[u("qi")].share_from), (5, u("owner")))
		self.assertEqual(rows[u("so")].share_from, u("qi"))

	def test_backfill_fills_givers_from_accepted_requests(self):
		from anant.services.team import backfill_share_from

		task = self.make_task()
		self._join("owner", "helper", 20, task)
		row = next(r for r in task.anant_team if r.user == u("helper"))
		frappe.db.set_value("Anant Task Member", row.name, "share_from", None)
		self.assertGreaterEqual(backfill_share_from(), 1)
		self.assertEqual(frappe.db.get_value("Anant Task Member", row.name, "share_from"), u("owner"))


class TestRequestNotifications(AnantTestCase):
	def test_people_put_on_a_task_are_told(self):
		task = self.make_task()  # made by Administrator
		self.assertTrue(any("Task Owner" in n.subject for n in _notes(u("owner"), task.name)))
		frappe.set_user(u("pm"))
		task.reload()
		task.append("anant_team", {"user": u("helper"), "member_role": "Contributor", "share": 0})
		task.save()
		frappe.set_user("Administrator")
		self.assertTrue(any("Contributor" in n.subject for n in _notes(u("helper"), task.name)))

	def test_making_your_own_task_tells_nobody(self):
		frappe.set_user(u("pm"))
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": f"Own {frappe.generate_hash(length=5)}",
				"anant_team": [{"user": u("pm"), "member_role": "Owner", "share": 100}],
			}
		).insert()
		frappe.set_user("Administrator")
		self.assertFalse(_notes(u("pm"), task.name))

	def test_one_notification_per_person_per_record(self):
		from anant.services import activity

		task = self.make_task()
		before = len(_notes(u("helper"), task.name))
		activity.notify(u("helper"), "First", doc=task)
		activity.notify([u("helper"), u("so")], "Second", doc=task)
		self.assertEqual(len(_notes(u("helper"), task.name)), before + 1)
		self.assertEqual(len(_notes(u("so"), task.name)), 1)

	def test_collaboration_notification_opens_the_answer(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		req = requests.ask_for_help(task.name, u("helper"), "Need a hand", 10)
		frappe.set_user("Administrator")
		link = _notes(u("helper"), req.name)[-1].link
		self.assertTrue(link.startswith("/desk/anant-my-work?answer=Anant%20Collaboration%20Request&name="))

	def test_leave_request_notification_opens_approvals(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("helper"))
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user("Administrator")
		self.assertEqual(ho.status, "Waiting for approval")
		self.assertEqual(_notes(u("pm"), ho.name)[-1].link, f"/desk/anant-approvals?open={ho.name}")

	def test_task_owner_hears_about_a_managers_offer_and_the_answer(self):
		from anant.services import activity

		task = self.make_task()
		frappe.set_user(u("pm"))
		req = requests.ask_for_help(task.name, u("helper"), "Short of hands", 40)
		self.assertTrue(any("offering 40" in n.subject for n in _notes(u("owner"), req.name)))
		activity.forget_notified()  # the answer comes in a later request
		frappe.set_user(u("helper"))
		requests.respond_help(req.name, False, "Busy this week")
		frappe.set_user("Administrator")
		self.assertTrue(any("declined your" in n.subject for n in _notes(u("pm"), req.name)))
		self.assertTrue(any("stays with you" in n.subject for n in _notes(u("owner"), req.name)))
		# other project managers are told whose request it was, not "your request"
		self.assertTrue(all("your collaboration request" not in n.subject for n in _notes(u("pm2"), req.name)))


class TestAdministratorsDecide(AnantTestCase):
	"""System Managers and Anant administrators approve requests and decide reviews by default, and
	the Administrator login is told about requests waiting for approval."""

	EMAIL = "anant.sysmgr@example.com"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from anant.patches.v2_0 import admins_decide

		admins_decide.execute()
		if not frappe.db.exists("User", cls.EMAIL):
			user = frappe.get_doc(
				{"doctype": "User", "email": cls.EMAIL, "first_name": "Sysmgr", "send_welcome_email": 0, "user_type": "System User"}
			).insert()
			user.add_roles("System Manager", "Projects User", "Employee")
		clear_cache()

	def test_system_manager_holds_decide_and_opens_the_team_board(self):
		from anant.api.home import team_board

		self.assertTrue(has_access(CAN_DECIDE, self.EMAIL))
		frappe.set_user(self.EMAIL)
		self.assertIn("by_state", team_board())

	def test_system_manager_sees_a_leave_request_on_approvals(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("helper"))
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user(self.EMAIL)
		self.assertIn(ho.name, [r["name"] for r in requests.approvals_for()])

	def test_administrator_is_told_about_requests_to_approve(self):
		task = self.make_task(helpers=["helper"])
		frappe.set_user(u("helper"))
		ho = requests.start_handover(task.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.set_user("Administrator")
		self.assertTrue(_notes("Administrator", ho.name))



class TestPr2PermissionsAndTaskForm(AnantTestCase):
	def test_project_manager_not_on_the_task_does_not_start_it(self):
		from anant.api.task import move

		task = self.make_task()
		frappe.set_user(u("pm"))
		self.assertNotIn("Start", [t["action"] for t in workflows.transitions_for(frappe.get_doc("Task", task.name))])
		self.assertRaises(frappe.PermissionError, move, task.name, "Start")
		# cancelling stays theirs
		self.assertIn("Cancel Task", [t["action"] for t in workflows.transitions_for(frappe.get_doc("Task", task.name))])

	def test_project_manager_on_the_task_starts_it(self):
		task = self.make_task(owner="pm")
		task = self.act("pm", task, "Start")
		self.assertEqual(task.anant_stage, "In progress")

	def test_screens_follow_permissions(self):
		from anant.api.home import my_work

		# every desk user may open the page; what it loads needs the permission
		page_roles = set(frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": "anant-my-work"}, pluck="role"))
		self.assertEqual(page_roles, {"Desk User"})
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.PermissionError, my_work)
		frappe.set_user("Administrator")

	def test_reason_is_named_after_the_step(self):
		self.assertIn("rejection", workflows.reason_needed_message("Reject"))
		self.assertIn("amendment", workflows.reason_needed_message("Request Amendment"))
		self.assertIn("'Hold'", workflows.reason_needed_message("Hold"))

	def test_task_owner_field_from_the_quick_entry(self):
		frappe.set_user(u("pm"))
		task = frappe.get_doc(
			{"doctype": "Task", "subject": f"Quick {frappe.generate_hash(length=5)}", "anant_task_owner": u("owner")}
		).insert()
		frappe.set_user("Administrator")
		task.reload()
		self.assertEqual([(r.user, r.member_role, r.share) for r in task.anant_team], [(u("owner"), "Owner", 100)])
		self.assertFalse(task.get("anant_task_owner"))

	def test_dependencies_both_ways(self):
		from anant.api.home import my_work
		from anant.events.task import dependency_links

		first = self.make_task()
		second = self.make_task()
		second.append("depends_on", {"task": first.name})
		second.save()
		links = dependency_links([first.name, second.name])
		self.assertEqual([d["task"] for d in links[second.name]["waits_for"]], [first.name])
		self.assertEqual([d["task"] for d in links[first.name]["needed_by"]], [second.name])
		self.assertFalse(links[second.name]["waits_for"][0]["done"])
		frappe.set_user(u("owner"))
		rows = {t.name: t for group in my_work()["by_state"].values() for t in group}
		self.assertEqual([d["task"] for d in rows[first.name].needed_by], [second.name])
		self.assertEqual([d["task"] for d in rows[second.name].blocked_by], [first.name])


class TestPr3ListsReportsWording(AnantTestCase):
	def test_inspection_names(self):
		from anant.constants import CAN_MANAGE_QUALITY, CAN_QUALITY, CHECK_DOCTYPES

		self.assertEqual(CHECK_DOCTYPES, {"Quality": "Anant Quality Inspection", "Safety": "Anant Safety Inspection"})
		from anant.constants import ACCESS_LABELS

		self.assertEqual((ACCESS_LABELS[CAN_QUALITY], ACCESS_LABELS[CAN_MANAGE_QUALITY]), ("Conduct quality inspections", "Manage quality inspections"))
		self.assertIn("Inspections", workflows.MEANINGS)
		self.assertNotIn("Checks", workflows.MEANINGS)
		for old in ("Anant Quality Check", "Anant Safety Check", "Anant Check Template"):
			self.assertFalse(frappe.db.exists("DocType", old))
		self.assertTrue(frappe.db.exists("Workflow", WF))
		self.assertIn("Inspection Pending", [s.state for s in frappe.get_doc("Workflow", WF).states])

	def test_task_lists_are_newest_first(self):
		from anant.api.home import my_work

		older = self.make_task()
		newer = self.make_task()
		frappe.db.set_value("Task", older.name, "creation", frappe.utils.add_days(frappe.utils.now_datetime(), -2))
		frappe.set_user(u("owner"))
		rows = [t.name for group in my_work()["by_state"].values() for t in group]
		self.assertLess(rows.index(newer.name), rows.index(older.name))

	def test_approvals_are_newest_first(self):
		first = self.make_task(helpers=["helper"])
		second = self.make_task(helpers=["helper"])
		frappe.set_user(u("helper"))
		a = requests.start_handover(first.name, "Leave this task", "Leaving", None, _exit_list())
		b = requests.start_handover(second.name, "Leave this task", "Leaving", None, _exit_list())
		frappe.db.set_value("Anant Handover", a.name, "creation", frappe.utils.add_days(frappe.utils.now_datetime(), -1))
		frappe.set_user(u("pm"))
		names = [r["name"] for r in requests.approvals_for()]
		self.assertLess(names.index(b.name), names.index(a.name))

	def test_report_rows_carry_what_the_cards_count(self):
		from anant.api.home import reports

		task = self.make_task()
		frappe.db.set_value("Task", task.name, "exp_end_date", frappe.utils.add_days(frappe.utils.today(), -3))
		frappe.set_user(u("pm"))
		row = next(r for r in reports()["task_rows"] if r["name"] == task.name)
		self.assertTrue(row["late"])
		self.assertEqual(row["days_late"], 3)
		self.assertFalse(row["done"])
		self.assertIn("first_inspections", row)

	def test_settings_workflows_need_write_on_anant_settings(self):
		from anant.api.settings import enable_workflow, make_working_copy, switch_preview, workflow_state

		for user in (u("owner"), u("pm")):
			frappe.set_user(user)
			self.assertRaises(frappe.PermissionError, workflow_state)
			self.assertRaises(frappe.PermissionError, switch_preview, WF)
			self.assertRaises(frappe.PermissionError, enable_workflow, WF)
			self.assertRaises(frappe.PermissionError, make_working_copy, WF)
		frappe.set_user("Administrator")
		self.assertTrue(workflow_state()["workflows"])


class TestPr4SecurityAndDataSafety(AnantTestCase):
	"""The architecture audit's fix-now items (F-01 is in TestBrokenWorkflowConditions)."""

	def tearDown(self):
		super().tearDown()
		frappe.flags.in_import = False
		drop_delegations({"from_user": ["in", [u("pm"), u("owner")]]})
		from anant.services.access import clear_delegation_cache

		clear_delegation_cache()

	# F-10 ---------------------------------------------------------------------------------------
	def test_saving_a_map_gives_no_permissions(self):
		from anant.constants import CAN_REVIEW

		before = {key: roles_with(key) for key in (CAN_REVIEW, CAN_DECIDE)}
		_wf_map, problems = workflows.save_map(WF, workflows.suggested_rows(WF), None, activate=True)
		self.assertFalse(problems)
		clear_cache()
		self.assertEqual(before, {key: roles_with(key) for key in (CAN_REVIEW, CAN_DECIDE)})

	# F-06 ---------------------------------------------------------------------------------------
	def test_guest_and_all_cannot_get_permissions(self):
		from anant.constants import CAN_WORK
		from anant.install import setup_project_access

		for role in ("Guest", "All", "Desk User"):
			self.assertRaises(frappe.PermissionError, grant, CAN_WORK, role)
		setup_project_access()
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": "Project", "role": ["in", ["Guest", "All"]]}))
		# a permission given to "All" by hand in Role Permission Manager still counts for nobody
		self.assertNotIn("All", roles_with(CAN_WORK))

	# F-03 ---------------------------------------------------------------------------------------
	def test_contributor_cannot_switch_off_the_team_guard(self):
		other = self.make_task()
		task = self.make_task(helpers=("helper",))
		frappe.set_user(u("helper"))
		doc = frappe.get_doc("Task", task.name)
		doc.template_task = other.name
		doc.append("anant_team", {"user": u("pm2"), "member_role": "Contributor", "share": 0})
		self.assertRaises(frappe.PermissionError, doc.save)
		doc = frappe.get_doc("Task", task.name)
		doc.template_task = other.name
		self.assertRaises(frappe.PermissionError, doc.save)

	def test_task_copied_from_a_template_keeps_its_team_guard(self):
		other = self.make_task()
		task = self.make_task(helpers=("helper",))
		frappe.db.set_value("Task", task.name, "template_task", other.name)
		frappe.set_user(u("helper"))
		doc = frappe.get_doc("Task", task.name)
		doc.append("anant_team", {"user": u("pm2"), "member_role": "Contributor", "share": 0})
		self.assertRaises(frappe.PermissionError, doc.save)

	def test_task_users_cannot_remove_what_a_task_waits_for(self):
		first = self.make_task()
		second = self.make_task()
		second.append("depends_on", {"task": first.name})
		second.save()
		frappe.set_user(u("owner"))
		doc = frappe.get_doc("Task", second.name)
		doc.set("depends_on", [])
		self.assertRaises(frappe.PermissionError, doc.save)
		# saving without touching it is fine
		doc = frappe.get_doc("Task", second.name)
		doc.description = "Notes"
		doc.save()

	# F-02 ---------------------------------------------------------------------------------------
	def test_delegation_needs_duties_an_active_delegate_and_a_limit(self):
		from anant.api.task import set_delegation

		frappe.set_user(u("owner"))  # works on tasks only: nothing to hand on
		self.assertRaises(frappe.PermissionError, set_delegation, u("helper"), today(), add_days(today(), 3))
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.ValidationError, set_delegation, u("pm2"), today(), add_days(today(), 400))
		frappe.set_user("Administrator")
		gone = "anant.gone@example.com"
		if not frappe.db.exists("User", gone):
			frappe.get_doc(
				{"doctype": "User", "email": gone, "first_name": "Gone", "send_welcome_email": 0, "enabled": 0}
			).insert()
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.PermissionError, set_delegation, gone, today(), add_days(today(), 3))
		self.assertTrue(set_delegation(u("pm2"), today(), add_days(today(), 3)))

	# F-05 ---------------------------------------------------------------------------------------
	def test_blind_audit_leaves_no_inspector_name_for_the_team(self):
		import json

		company = _company()
		if not company:
			self.skipTest("needs a company")
		_company_settings(company, hide_inspector_from_team=1)
		try:
			task = self.make_task()
			task.company = company
			task.save()
			check = checks.plan_check(task, "Test panel check")
			checks.open_check(check, u("qi"))
			self.assertFalse(frappe.db.exists("ToDo", {"reference_name": check.name, "allocated_to": u("qi")}))
			frappe.set_user(u("qi"))
			checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "0.5"}], finish=True)
			frappe.set_user(u("owner"))
			doc = frappe.get_doc(check.doctype, check.name)
			doc.apply_fieldlevel_read_permissions()
			self.assertNotIn(u("qi"), json.dumps(doc.as_dict(), default=str))
			self.assertFalse(frappe.get_all("Version", filters={"ref_doctype": check.doctype, "docname": check.name}))
			frappe.set_user(u("viewer"))
			rows = frappe.get_list("Anant Activity", filters={"task": task.name}, fields=["name", "user"])
			self.assertTrue(rows)
			self.assertFalse([r for r in rows if r.get("user") == u("qi")])
		finally:
			_company_settings(company, hide_inspector_from_team=0)

	# F-04 ---------------------------------------------------------------------------------------
	def test_data_import_runs_the_task_rules(self):
		task = self.make_task(helpers=("helper",))
		frappe.flags.in_import = True
		frappe.set_user(u("owner"))
		doc = frappe.get_doc("Task", task.name)
		doc.anant_rework_count = 5
		self.assertRaises(frappe.PermissionError, doc.save)
		frappe.set_user(u("helper"))
		doc = frappe.get_doc("Task", task.name)
		doc.append("anant_team", {"user": u("pm2"), "member_role": "Contributor", "share": 0})
		self.assertRaises(frappe.PermissionError, doc.save)
		# an imported task is logged like any other
		frappe.set_user("Administrator")
		new = frappe.get_doc({"doctype": "Task", "subject": "Imported row"}).insert()
		self.assertTrue(frappe.db.exists("Anant Activity", {"task": new.name}))


class TestPr5CorrectnessAndScale(AnantTestCase):
	"""The architecture audit's correctness and scale items, and the three review gaps."""

	def _extension(self, task):
		frappe.set_user(u("owner"))
		ext = requests.request_extension(task.name, add_days(today(), 20), "Waiting on a supplier")
		frappe.set_user("Administrator")
		return ext

	# F-18 ---------------------------------------------------------------------------------------
	def test_a_manager_on_the_task_does_not_decide_its_requests(self):
		task = self.make_task(helpers=("pm2",))
		ext = self._extension(task)
		self.assertNotIn(u("pm2"), requests.step_approvers(ext))
		from anant.services.common import approvers_for

		self.assertNotIn(u("pm2"), approvers_for(task))
		frappe.set_user(u("pm2"))
		self.assertRaises(frappe.PermissionError, requests.decide_extension, ext.name, True)
		self.assertNotIn(ext.name, [r["name"] for r in requests.approvals_for()])
		frappe.set_user(u("pm"))
		self.assertIn(ext.name, [r["name"] for r in requests.approvals_for()])
		requests.decide_extension(ext.name, True)

	# former members -----------------------------------------------------------------------------
	def test_someone_who_left_the_task_cannot_approve_or_review_it(self):
		task = self.make_task(helpers=("pm2",))
		task.set("anant_team", [r for r in task.anant_team if r.user != u("pm2")])
		task.save()
		self.assertIn(u("pm2"), frappe.db.get_value("Task", task.name, "anant_former_members"))
		ext = self._extension(task)
		self.assertNotIn(u("pm2"), requests.step_approvers(ext))
		frappe.set_user(u("pm2"))
		self.assertRaisesRegex(frappe.PermissionError, "were previously assigned", requests.decide_extension, ext.name, True)

	# F-12 ---------------------------------------------------------------------------------------
	def test_two_people_assigned_at_once_give_one_owner(self):
		from frappe.desk.form.assign_to import add

		task = self.legacy_task(subject="Assigned to two")
		add({"assign_to": [u("owner"), u("helper")], "doctype": "Task", "name": task.name})
		roles = frappe.get_all(
			"Anant Task Member", filters={"parenttype": "Task", "parent": task.name}, pluck="member_role"
		)
		self.assertEqual(sorted(roles), ["Contributor", "Owner"])

	# F-13 ---------------------------------------------------------------------------------------
	def test_borrowed_roles_stay_in_their_request(self):
		import threading

		from anant.services.access import acting_roles

		frappe.set_user(u("owner"))
		seen = {}

		def other_request():
			# another request on another thread of the same worker
			frappe.local.session = frappe._dict(user="Guest")
			seen["roles"] = frappe.get_roles()

		with acting_roles(u("pm")):
			self.assertIn("Anant Project Manager", frappe.get_roles())
			worker = threading.Thread(target=other_request)
			worker.start()
			worker.join()
		self.assertEqual(seen["roles"], ["Guest"])
		self.assertNotIn("Anant Project Manager", frappe.get_roles())
		frappe.set_user("Administrator")

	# F-07 ---------------------------------------------------------------------------------------
	def test_review_shares_are_taken_back_when_the_review_ends(self):
		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		shared = lambda: frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task.name, "user": u("reviewer")})  # noqa: E731
		self.assertTrue(shared())
		task = self.act("pm", task, "Send for Inspection")  # the review is over: approved on to inspection
		self.assertFalse(shared())
		self.assertFalse(frappe.db.exists("Anant Task Share", {"task": task.name, "reason": "Review"}))

	def test_inspection_share_is_taken_back_once_it_passes(self):
		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		shared = lambda: frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task.name, "user": u("qi")})  # noqa: E731
		self.assertTrue(shared())
		frappe.set_user(u("qi"))
		checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "0.5"}], finish=True)
		frappe.set_user("Administrator")
		self.assertFalse(shared())

	def test_a_share_given_by_hand_is_never_taken_back(self):
		from anant.services.team import release, share_read

		task = self.make_task()
		frappe.share.add_docshare("Task", task.name, u("viewer"), read=1, flags={"ignore_share_permission": True})
		share_read(task.name, u("viewer"), "Review")
		release(task.name, "Review")
		self.assertTrue(frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task.name, "user": u("viewer")}))

	# F-17 ---------------------------------------------------------------------------------------
	def test_closed_tasks_never_push_open_work_off_my_work(self):
		from anant.api import home

		old_open = self.make_task()
		for _i in range(3):
			done = self.make_task()
			frappe.db.set_value("Task", done.name, {"anant_stage": "Done", "status": "Completed"})
		limits = (home.OPEN_LIMIT, home.RECENT_CLOSED)
		home.OPEN_LIMIT, home.RECENT_CLOSED = 50, 1
		try:
			frappe.set_user(u("owner"))
			names = [t.name for group in home.my_work()["by_state"].values() for t in group]
		finally:
			home.OPEN_LIMIT, home.RECENT_CLOSED = limits
			frappe.set_user("Administrator")
		self.assertIn(old_open.name, names)

	# F-09 ---------------------------------------------------------------------------------------
	def test_approvals_look_up_each_kind_of_approver_once(self):
		from anant.services import common

		for _i in range(3):
			self._extension(self.make_task())
		calls = []
		real = common.people_with_access_on

		def counting(*args, **kwargs):
			calls.append(1)
			return real(*args, **kwargs)

		common.people_with_access_on = counting
		try:
			frappe.set_user(u("pm"))
			rows = [r for r in requests.approvals_for() if r["kind"] == "extension"]
		finally:
			common.people_with_access_on = real
			frappe.set_user("Administrator")
		self.assertGreaterEqual(len(rows), 3)
		# one look-up per project and company (these tasks share one), not one per request
		self.assertLess(len(calls), len(rows))

	# F-14 ---------------------------------------------------------------------------------------
	def test_hot_lookups_have_indexes(self):
		for table, column in (
			("tabAnant Task Member", "user"),
			("tabAnant Review Round", "status"),
			("tabAnant Delegation", "to_user"),
		):
			rows = frappe.db.sql(f"show index from `{table}` where Column_name = %s", column)
			self.assertTrue(rows, f"{table}.{column} has no index")

	# F-11 ---------------------------------------------------------------------------------------
	def test_migrate_queues_nothing_when_nothing_is_missing(self):
		from anant.services import backfill

		backfill.run()
		queued = []
		real = frappe.enqueue
		frappe.enqueue = lambda *a, **k: queued.append(a)
		try:
			backfill.enqueue()
		finally:
			frappe.enqueue = real
		self.assertEqual(queued, [])

	# F-08 ---------------------------------------------------------------------------------------
	def test_uninstall_gives_back_standard_permission_rows(self):
		from anant import install

		doctype = "Note"
		if frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			self.skipTest("Note already has custom permissions on this site")
		install._add_perm(doctype, "Anant Viewer", ("read",))
		self.assertIn(doctype, install._copied_perms())
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Anant Viewer"})
		install.restore_standard_perms()
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": doctype}))

	# activity log ---------------------------------------------------------------------------------
	def test_deleting_a_task_keeps_its_activity(self):
		task = self.make_task()
		name = task.name
		before = frappe.db.count("Anant Activity", {"task": name})
		self.assertTrue(before)
		frappe.delete_doc("Task", name, force=True)
		self.assertGreater(frappe.db.count("Anant Activity", {"task": name}), before)


class TestPr6StructureAndQuality(AnantTestCase):
	"""The architecture audit's structure and code-quality items."""

	# F-15 ---------------------------------------------------------------------------------------
	def test_stage_map_imports_no_other_anant_service(self):
		import ast
		import inspect

		from anant.services import stage_map

		# at module level: a function may import lazily (no import cycle at load time)
		tree = ast.parse(inspect.getsource(stage_map))
		imported = {n.module for n in tree.body if isinstance(n, ast.ImportFrom)} | {
			a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names
		}
		self.assertFalse([m for m in imported if m and m.startswith("anant.services")])
		# older callers still find everything through workflows
		self.assertIs(workflows.get_map, stage_map.get_map)

	def test_legacy_import_is_not_loaded_by_the_core(self):
		"""No module in the normal path imports anant.legacy at load time (only inside functions)."""
		import ast
		import pathlib

		import anant

		root = pathlib.Path(anant.__file__).parent
		for path in [*root.glob("services/*.py"), *root.glob("api/*.py"), *root.glob("events/*.py"), root / "hooks.py", root / "install.py"]:
			tree = ast.parse(path.read_text())
			top = [n for n in tree.body if isinstance(n, ast.ImportFrom | ast.Import)]
			names = [n.module for n in top if isinstance(n, ast.ImportFrom)] + [a.name for n in top if isinstance(n, ast.Import) for a in n.names]
			self.assertFalse([m for m in names if m and m.startswith("anant.legacy")], path.name)

	# F-16 ---------------------------------------------------------------------------------------
	def test_a_failed_action_leaves_no_flags_for_the_next(self):
		from anant.services.access import ACTION_FLAGS, clears_acting_for

		@clears_acting_for
		def fails_early():
			frappe.flags.anant_acting_for = u("pm")
			frappe.flags.anant_level_notes = "half written"
			raise frappe.ValidationError("before any try block")

		self.assertRaises(frappe.ValidationError, fails_early)
		self.assertFalse([f for f in ACTION_FLAGS if frappe.flags.get(f)])

	def test_an_inner_action_leaves_the_outer_ones_flags(self):
		from anant.services.access import clears_acting_for

		@clears_acting_for
		def inner():
			return None

		@clears_acting_for
		def outer():
			frappe.flags.anant_acting_for = u("pm")
			inner()
			return frappe.flags.anant_acting_for

		self.assertEqual(outer(), u("pm"))
		self.assertFalse(frappe.flags.get("anant_acting_for"))

	# F-23 ---------------------------------------------------------------------------------------
	def test_a_switched_off_feature_refuses_its_endpoints(self):
		from anant.api import task as task_api

		task = self.make_task()
		check = checks.plan_check(task, "Test panel check")
		checks.open_check(check, u("qi"))
		frappe.db.set_single_value("Anant Settings", "enable_quality_checks", 0)
		try:
			frappe.set_user(u("qi"))
			self.assertRaises(
				frappe.PermissionError, task_api.save_check, check.doctype, check.name, [{"idx": 1, "reading": "0.5"}], None, 1
			)
			self.assertRaises(frappe.PermissionError, task_api.check_list, "Quality")
			frappe.set_user(u("pm"))
			self.assertRaises(frappe.PermissionError, task_api.add_check, task.name, "Test panel check")
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value("Anant Settings", "enable_quality_checks", 1)
		frappe.db.set_single_value("Anant Settings", "enable_reviews", 0)
		try:
			frappe.set_user(u("pm"))
			self.assertRaises(frappe.PermissionError, task_api.decide, "nothing", "Approved", "")
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value("Anant Settings", "enable_reviews", 1)

	# F-24 ---------------------------------------------------------------------------------------
	def test_bulk_owner_change_needs_the_assign_permission(self):
		from anant.api.task import bulk_assign_owner
		from anant.constants import CAN_ASSIGN

		task = self.make_task(helpers=("helper",))
		with taken_away(CAN_ASSIGN, "Anant Project Manager"):
			try:
				frappe.set_user(u("pm"))  # decides, but cannot assign task users now
				self.assertRaises(frappe.PermissionError, bulk_assign_owner, [task.name], u("helper"))
			finally:
				frappe.set_user("Administrator")

	# F-26 ---------------------------------------------------------------------------------------
	def test_migrate_logs_the_permission_rows_it_reverts(self):
		from anant.install import lock_service_doctypes

		row = frappe.db.get_value("Custom DocPerm", {"parent": "Anant Handover", "role": "Anant Team Member", "permlevel": 0})
		if not row:
			from frappe.permissions import add_permission

			add_permission("Anant Handover", "Anant Team Member", 0)
			row = frappe.db.get_value("Custom DocPerm", {"parent": "Anant Handover", "role": "Anant Team Member", "permlevel": 0})
		frappe.db.set_value("Custom DocPerm", row, "write", 1)
		lock_service_doctypes()
		self.assertEqual(frappe.db.get_value("Custom DocPerm", row, "write"), 0)
		self.assertTrue(frappe.db.exists("Error Log", {"method": "Anant set its service records back to read only"}))

	def test_company_filled_in_from_the_project_does_not_block_the_team(self):
		"""A task whose company is filled in from its project can still be saved by its own users
		(the company is protected only against someone choosing another one)."""
		company = _company()
		if not company:
			self.skipTest("needs a company")
		project = frappe.get_doc({"doctype": "Project", "project_name": f"Fill {frappe.generate_hash(length=5)}", "company": company}).insert()
		task = self.make_task()
		frappe.db.set_value("Task", task.name, {"project": project.name, "company": None})
		frappe.set_user(u("owner"))
		doc = frappe.get_doc("Task", task.name)
		doc.description = "Notes"
		doc.save()
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Task", task.name, "company"), company)


class TestV1Sidebar(AnantTestCase):
	"""The sidebar version 16 made from the v1 Anant menu sent the desktop icon to a dead page."""

	def make(self, title, links):
		frappe.get_doc({"doctype": "Module Def", "module_name": title, "custom": 1, "app_name": "anant"}).db_insert()
		sb = frappe.get_doc(
			{"doctype": "Sidebar", "title": title, "module": title, "standard": 0, "merged_from": '["Anant"]'}
		)
		sb.name = title
		sb.db_insert()
		for i, (link_type, link_to) in enumerate(links, 1):
			row = frappe.get_doc(
				{
					"doctype": "Sidebar Item",
					"parent": title,
					"parenttype": "Sidebar",
					"parentfield": "items",
					"idx": i,
					"label": link_to,
					"type": "Link",
					"link_type": link_type,
					"link_to": link_to,
				}
			)
			row.db_insert()

	def test_old_sidebar_with_dead_links_goes(self):
		from anant.patches.v2_0 import remove_v1_sidebar

		if not frappe.db.has_column("Sidebar", "merged_from"):
			self.skipTest("no merged sidebars on this version")
		self.make("Anant Old Test", [("DocType", "Task Exit Request"), ("Page", "anant")])
		self.make("Anant Kept Test", [("DocType", "Task Exit Request"), ("DocType", "User")])
		try:
			remove_v1_sidebar.execute()
			self.assertFalse(frappe.db.exists("Sidebar", "Anant Old Test"))
			self.assertFalse(frappe.db.exists("Module Def", "Anant Old Test"))
			# a live link outside Anant keeps it
			self.assertTrue(frappe.db.exists("Sidebar", "Anant Kept Test"))
			self.assertTrue(frappe.db.exists("Sidebar", "Anant"))
		finally:
			for name in ("Anant Old Test", "Anant Kept Test"):
				frappe.db.delete("Sidebar Item", {"parent": name, "parenttype": "Sidebar"})
				frappe.db.delete("Sidebar", {"name": name})
				frappe.db.delete("Module Def", {"name": name})


# ================================================================ connected apps (Techo Solar)


@contextmanager
def techo_solar_sync(on=1):
	"""Techo Solar "installed" and task sync with it switched on in Anant Settings, for the block."""
	from unittest.mock import patch

	from anant.services import connected_apps

	before = frappe.db.get_single_value("Anant Settings", "sync_techo_solar")
	frappe.db.set_single_value("Anant Settings", "sync_techo_solar", on)
	frappe.clear_cache(doctype="Anant Settings")
	try:
		with patch.object(connected_apps, "_installed", lambda app: True):
			yield connected_apps
	finally:
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", before or 0)
		frappe.clear_cache(doctype="Anant Settings")


def _connected_logs(task_name):
	return frappe.get_all(
		"Anant Activity", filters={"task": task_name, "activity_type": "Connected app"}, pluck="summary"
	)


class TestConnectedApps(AnantTestCase):
	"""Techo Solar writes tasks through connected_apps.save_task (a Task workflow is active here)."""

	def test_on_by_default_and_never_for_a_missing_app(self):
		from anant.services import connected_apps

		# a new site gets the switch on (company rule: connected apps sync once installed)
		self.assertEqual(frappe.get_meta("Anant Settings").get_field("sync_techo_solar").default, "1")
		# an app that is not installed never syncs, whatever the switch says
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", 1)
		frappe.clear_cache(doctype="Anant Settings")
		self.assertFalse(connected_apps.sync_on("techo_solar"))
		self.assertIsNone(connected_apps.save_task("techo_solar", {"subject": "Not made"}, owner=u("owner")))
		with techo_solar_sync(on=0) as ca:
			self.assertFalse(ca.sync_on("techo_solar"))
			self.assertIsNone(ca.save_task("techo_solar", {"subject": "Not made"}, owner=u("owner")))
		with techo_solar_sync() as ca:
			self.assertTrue(ca.sync_on("techo_solar"))
			self.assertFalse(ca.sync_on("some_other_app"))

	def test_new_task_gets_owner_from_app(self):
		with techo_solar_sync() as ca:
			# the app acts as a user who cannot assign task users: the owner it names is kept
			frappe.set_user(u("viewer"))
			name = ca.save_task(
				"techo_solar",
				{"subject": "Snag SNG-0001 at Block A", "anant_stage": "Done", "status": "Completed"},
				owner=u("owner"),
			)
			frappe.set_user("Administrator")
		task = frappe.get_doc("Task", name)
		self.assertEqual(task.subject, "Snag SNG-0001 at Block A")
		self.assertEqual([(r.user, r.member_role) for r in task.anant_team], [(u("owner"), "Owner")])
		# Anant's own fields and the status are never written by the app
		self.assertEqual(task.anant_stage, "Not started")
		self.assertEqual(task.workflow_state, "To Do")

	def test_owner_falls_back_to_record_creator(self):
		ref = frappe._dict(doctype="ToDo", name="x", owner=u("helper"))
		with techo_solar_sync() as ca:
			name = ca.save_task("techo_solar", {"subject": "From a record"}, owner="nobody@example.com", reference=ref)
		self.assertEqual(frappe.get_doc("Task", name).anant_team[0].user, u("helper"))

	def test_workflow_is_not_moved(self):
		task = self.make_task()
		with techo_solar_sync() as ca:
			frappe.set_user(u("viewer"))
			name = ca.save_task(
				"techo_solar",
				{"description": "Updated by the field app", "exp_end_date": add_days(today(), 12)},
				task=task.name,
				stage="Done",
				note="Final Approved (Locked)",
			)
			frappe.set_user("Administrator")
		task.reload()
		self.assertEqual(name, task.name)
		self.assertEqual(task.workflow_state, "To Do")
		self.assertEqual(task.anant_stage, "Not started")
		# values are saved, including the due date (protected while deadline extensions are on)
		self.assertEqual(task.description, "Updated by the field app")
		self.assertEqual(getdate(task.exp_end_date), getdate(add_days(today(), 12)))
		logs = _connected_logs(task.name)
		self.assertEqual(len(logs), 1)
		self.assertIn("Final Approved (Locked)", logs[0])
		self.assertIn("workflow was not moved", logs[0])

	def test_unknown_stage(self):
		with techo_solar_sync() as ca:
			self.assertRaises(frappe.ValidationError, ca.save_task, "techo_solar", {"subject": "x"}, stage="Approved")

	def test_site_alerts_need_a_site(self):
		from anant.services import connected_apps

		task = self.make_task()
		with techo_solar_sync():
			self.assertEqual(connected_apps.site_alerts(task), [])
		task.techo_site = "Some site"  # the field only exists with Techo Solar installed
		self.assertEqual(connected_apps.site_alerts(task), [])  # sync off: nothing shown


@contextmanager
def field_sync(on=0):
	"""Techo Solar "installed", and the viewer's login is its field app's sync user. The link is off by default."""
	from unittest.mock import patch

	def other(app, name):
		if name == "is_field_sync":
			return lambda task: frappe.session.user == u("viewer") and task.get("description") == "From the field"
		return None

	with techo_solar_sync(on=on) as ca, patch.object(ca, "_other", other):
		yield ca


class FieldTaskMixin:
	def field_task(self, **kw):
		task = self.make_task(**kw)
		frappe.db.set_value("Task", task.name, "description", "From the field")
		return task

	def send(self, ca, task, stage, **values):
		frappe.set_user(u("viewer"))
		try:
			return ca.save_field_task("techo_solar", values, task=task.name, stage=stage)
		finally:
			frappe.set_user("Administrator")

	def refused(self, ca, task, stage, words):
		with self.assertRaises(frappe.ValidationError) as e:
			self.send(ca, task, stage)
		self.assertIn(words, str(e.exception))


class TestFieldTasks(FieldTaskMixin, AnantTestCase):
	"""Tasks the field app syncs (a Task workflow is active here)."""

	def at(self, task):
		return tuple(frappe.db.get_value("Task", task.name, ["status", "anant_stage", "workflow_state"]))

	def test_status_stage_and_step_move_together(self):
		for on in (0, 1):
			task = self.field_task()
			with field_sync(on) as ca:
				self.send(ca, task, "In progress", status="Working")
				self.assertEqual(self.at(task), ("Working", "In progress", "Working"))
				self.send(ca, task, "Done", status="Completed")
				self.assertEqual(self.at(task), ("Completed", "Done", "Completed"))
				# sent again: nothing changes, and a closed task is not opened again
				self.send(ca, task, "Done", status="Completed")
				self.refused(ca, task, "In progress", "already Done")

	def test_new_task_that_is_already_finished(self):
		with field_sync() as ca:
			frappe.set_user(u("viewer"))
			values = {"subject": "Grid approval", "description": "From the field", "status": "Completed"}
			name = ca.save_field_task("techo_solar", values, stage="Done")
			frappe.set_user("Administrator")
		self.assertEqual(self.at(frappe._dict(name=name)), ("Completed", "Done", "Completed"))

	def test_everybody_else_keeps_the_rule(self):
		task, office = self.field_task(), self.make_task()
		with field_sync() as ca:
			# another login, and a task that is not the field app's
			frappe.set_user(u("helper"))
			self.assertRaises(
				frappe.PermissionError, ca.save_field_task, "techo_solar", {}, task=task.name, stage="Done"
			)
			frappe.set_user(u("viewer"))
			self.assertRaises(
				frappe.PermissionError, ca.save_field_task, "techo_solar", {}, task=office.name, stage="Done"
			)
			# a save that only claims to be the sync, by another login or making the task look like a field one
			for user, name in (("helper", task.name), ("viewer", office.name)):
				frappe.set_user(u(user))
				doc = frappe.get_doc("Task", name)
				doc.flags.anant_field_sync = doc.flags.from_connected_app = "techo_solar"
				doc.description, doc.status = "From the field", "Completed"
				self.assertRaises(frappe.PermissionError, doc.save, ignore_permissions=True)
			# the sync user's own ordinary save
			frappe.set_user(u("viewer"))
			doc = frappe.get_doc("Task", task.name)
			doc.status = "Completed"
			self.assertRaises(frappe.PermissionError, doc.save, ignore_permissions=True)

	def test_an_open_review_blocks(self):
		task = self.field_task()
		self.act("owner", task, "Start")
		self.act("owner", task, "Submit for Review")
		before = self.at(task)
		with field_sync() as ca:
			self.refused(ca, task, "Done", "in review")
			self.refused(ca, task, "Cancelled", "in review")
			self.send(ca, task, "In progress", status="Working", priority="High")
		self.assertEqual(self.at(task), before)
		self.assertEqual(frappe.db.get_value("Task", task.name, "priority"), "High")

	def test_inspections_and_stop_work_block_and_nothing_is_saved(self):
		for doctype, values, words in (
			("Anant Quality Inspection", {"status": "Open"}, "inspections must be passed"),
			("Anant Safety Inspection", {"status": "Failed", "stop_work": 1}, "Stop Work Order"),
		):
			task = self.field_task()
			check = frappe.get_doc({"doctype": doctype, "task": task.name, **values})
			check.name = frappe.generate_hash(length=10)
			check.db_insert()
			with field_sync() as ca:
				with self.assertRaises(frappe.ValidationError) as e:
					self.send(ca, task, "Done", priority="Urgent")
				self.assertIn(words, str(e.exception))
			self.assertEqual(self.at(task)[1], "Not started")
			self.assertNotEqual(frappe.db.get_value("Task", task.name, "priority"), "Urgent")


class TestFieldTasksNoWorkflow(FieldTaskMixin, TestNoWorkflow):
	def test_field_task_is_completed(self):
		task = self.field_task()
		with field_sync() as ca:
			self.send(ca, task, "In progress", status="Overdue", exp_end_date=add_days(today(), -2))
			self.assertEqual(frappe.db.get_value("Task", task.name, ["status", "anant_stage"]), ("Overdue", "In progress"))
			self.send(ca, task, "Done", status="Completed")
		self.assertEqual(frappe.db.get_value("Task", task.name, ["status", "anant_stage"]), ("Completed", "Done"))

	def test_field_task_with_no_owner(self):
		task = self.legacy_task(description="From the field")
		frappe.db.delete("Anant Task Member", {"parent": task.name})
		with field_sync() as ca:
			self.send(ca, task, "Done", status="Completed")
		self.assertEqual(frappe.db.get_value("Task", task.name, "anant_stage"), "Done")


class TestConnectedAppsNoWorkflow(TestNoWorkflow):
	"""With no Task workflow the stage the app reports moves the task, through Anant's checks."""

	def test_new_task_starts_at_stage(self):
		with techo_solar_sync() as ca:
			name = ca.save_task("techo_solar", {"subject": "Started in the field"}, stage="In progress", owner=u("owner"))
		task = frappe.get_doc("Task", name)
		self.assertEqual((task.status, task.anant_stage), ("Working", "In progress"))

	def test_stage_moves_and_checks_still_apply(self):
		task = self.make_task()
		with techo_solar_sync() as ca:
			ca.save_task("techo_solar", {}, task=task.name, stage="In progress")
			self.assertEqual(frappe.db.get_value("Task", task.name, "status"), "Working")
			ca.save_task("techo_solar", {}, task=task.name, stage="In review")
			self.assertEqual(frappe.db.get_value("Task", task.name, "anant_stage"), "In review")
			# sending work back needs amendment remarks: the move is refused, the other values are saved
			ca.save_task("techo_solar", {"description": "Kept"}, task=task.name, stage="Changes needed")
		task.reload()
		self.assertEqual(task.anant_stage, "In review")
		self.assertEqual(task.status, "Pending Review")
		self.assertEqual(task.description, "Kept")
		logs = _connected_logs(task.name)
		self.assertTrue(any("remains at" in s for s in logs), logs)


class TestSettingsReplaceSetup(AnantTestCase):
	"""Anant Setup is gone: its parts are tabs of Anant Settings, and sample data, "Existing tasks"
	and the workflow flaw check went with it."""

	def test_settings_hold_what_setup_held(self):
		meta = frappe.get_meta("Anant Settings")
		for field in ("workflows_html", "company_settings_html", "standard_screens_html", "enable_reviews"):
			self.assertTrue(meta.has_field(field), field)
		for field in ("demo_project", "setup_complete"):
			self.assertFalse(meta.has_field(field), field)
		self.assertFalse(frappe.db.exists("Page", "anant-setup"))
		self.assertFalse(frappe.get_meta("Workflow").has_field("anant_check_flaws"))
		self.assertFalse(hasattr(workflows, "check_map_flaws"))

	def test_patch_removes_the_old_page_and_field(self):
		from frappe.custom.doctype.custom_field.custom_field import create_custom_field

		from anant.patches.v2_0 import settings_replace_setup

		create_custom_field("Workflow", {"fieldname": "anant_check_flaws", "label": "Old advice", "fieldtype": "Check"})
		if not frappe.db.exists("Page", "anant-setup"):
			frappe.get_doc(
				{"doctype": "Page", "name": "anant-setup", "page_name": "anant-setup", "title": "Anant Setup", "module": "Anant", "standard": "No"}
			).db_insert()  # a Page is only made through insert() in developer mode
		settings_replace_setup.execute()
		settings_replace_setup.execute()  # running it again is harmless
		self.assertFalse(frappe.db.exists("Page", "anant-setup"))
		self.assertFalse(frappe.db.exists("Custom Field", {"dt": "Workflow", "fieldname": "anant_check_flaws"}))

	def test_someone_who_only_sets_anant_up_starts_in_settings(self):
		from anant.constants import CAN_SETUP, HOME_BY_ACCESS

		self.assertEqual(HOME_BY_ACCESS[-1], (CAN_SETUP, "anant-settings"))
		self.assertNotIn("anant-setup", {page for _key, page in HOME_BY_ACCESS})


class TestRefinements(AnantTestCase):
	"""Email notifications, Script Reports, indexes, paging and rate limits."""

	def tearDown(self):
		super().tearDown()
		frappe.db.set_single_value("Anant Settings", "email_notifications", 1)
		frappe.clear_cache(doctype="Anant Settings")

	def _last_type(self, user, task):
		return frappe.db.get_value(
			"Notification Log", {"for_user": user, "document_name": task}, "type", order_by="creation desc"
		)

	def test_notifications_email_through_anants_notification_type(self):
		from anant.services import activity

		if not frappe.db.exists("DocType", "Notification Type"):
			self.skipTest("this Frappe has no Notification Types")
		self.assertTrue(frappe.db.exists("Notification Type", activity.NOTIFICATION_TYPE))
		task = self.make_task()
		activity.forget_notified()
		activity.notify(u("owner"), "Emailed", doctype="Task", name=task.name)
		self.assertEqual(self._last_type(u("owner"), task.name), "Anant")
		# switched off: the bell only
		frappe.db.set_single_value("Anant Settings", "email_notifications", 0)
		frappe.clear_cache(doctype="Anant Settings")
		self.assertEqual(activity.notification_type(), "Alert")
		activity.forget_notified()
		activity.notify(u("owner"), "Bell only", doctype="Task", name=task.name)
		self.assertEqual(self._last_type(u("owner"), task.name), "Alert")

	def test_everyone_gets_anant_ticked_once(self):
		from anant.install import email_anant_notifications
		from anant.services.activity import NOTIFICATION_TYPE

		if not frappe.get_meta("Notification Settings").has_field("email_notification_types"):
			self.skipTest("this Frappe has no per-type email settings")
		user = u("owner")
		if not frappe.db.exists("Notification Settings", user):
			frappe.get_doc({"doctype": "Notification Settings", "name": user}).insert(ignore_permissions=True)
		settings = frappe.get_doc("Notification Settings", user)
		settings.email_notification_types = [r for r in settings.email_notification_types if r.notification_type != NOTIFICATION_TYPE]
		settings.save(ignore_permissions=True)
		email_anant_notifications()
		email_anant_notifications()  # running it again adds nothing
		rows = [r for r in frappe.get_doc("Notification Settings", user).email_notification_types if r.notification_type == NOTIFICATION_TYPE]
		self.assertEqual(len(rows), 1)

	def test_reports_are_standard_script_reports(self):
		from frappe.desk.query_report import run

		self.assertFalse(frappe.db.exists("Page", "anant-reports"))
		names = ("Anant Task Delivery", "Anant Project Summary", "Anant Inspection Results", "Anant Time in State")
		late = self.make_task()
		frappe.db.set_value("Task", late.name, "exp_end_date", add_days(today(), -2))
		for name in names:
			report = frappe.get_doc("Report", name)
			self.assertEqual((report.report_type, report.ref_doctype), ("Script Report", "Anant Activity"))
			result = run(name, filters={})
			self.assertTrue(result["columns"], name)
		late_run = run("Anant Task Delivery", filters={"show": "Late"})
		rows = late_run["result"]
		self.assertIn(late.name, [r["task"] for r in rows])
		self.assertTrue(all(r["days_late"] > 0 for r in rows))
		# with Show set, the first card counts the rows shown, not every task
		shown = late_run["report_summary"][0]
		self.assertEqual((shown["label"], shown["value"]), ("Displayed", len(rows)))
		# "View reports" (report on Anant Activity) decides who opens them
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, run, "Anant Task Delivery", filters={})

	def test_lists_and_task_stage_are_indexed(self):
		def indexed(doctype, column):
			return bool(frappe.db.sql(f"show index from `tab{doctype}` where Column_name = %s", column))  # nosec

		for doctype, column in (
			("Anant Quality Inspection", "status"),
			("Anant Quality Inspection", "inspector"),
			("Anant Safety Inspection", "status"),
			("Anant Handover", "status"),
			("Anant Deadline Extension", "status"),
			("Anant Collaboration Request", "status"),
			("Task", "anant_stage"),
		):
			self.assertTrue(indexed(doctype, column), f"{doctype}.{column}")

	def test_my_work_shows_a_page_and_says_there_is_more(self):
		from anant.api import home

		first, second = self.make_task(), self.make_task()
		frappe.set_user(u("owner"))
		data = home.my_work(open_limit=1)
		listed = {t.name for group in data["by_state"].values() for t in group if not t.is_closed}
		self.assertTrue(data["more"])
		self.assertEqual(data["open_limit"], 1)
		self.assertEqual(len(listed & {first.name, second.name}), 1)
		self.assertIn(second.name, listed)  # newest first
		self.assertEqual(home._page_size(10**9), home.OPEN_LIMIT_MAX)  # "Show more" has a ceiling

	def test_cancelled_tasks_never_take_the_places_of_finished_ones(self):
		from anant.api import home

		done, cancelled = self.make_task(), self.make_task()
		frappe.db.set_value("Task", done.name, {"anant_stage": "Done", "status": "Completed"})
		frappe.db.set_value("Task", cancelled.name, {"anant_stage": "Cancelled", "status": "Cancelled"})  # changed last
		before = home.RECENT_CLOSED
		home.RECENT_CLOSED = 1
		try:
			frappe.set_user(u("pm"))
			names = {t.name for group in home.team_board()["by_state"].values() for t in group}
		finally:
			home.RECENT_CLOSED = before
		self.assertIn(done.name, names)
		self.assertNotIn(cancelled.name, names)

	def test_heavy_endpoints_are_rate_limited(self):
		from anant.api import task as task_api

		def layers(f):
			while f is not None:
				yield f
				f = getattr(f, "__wrapped__", None)

		for fn in ("bulk_assign_owner", "bulk_add_check", "bulk_move", "bulk_approve", "check_certificate", "add_comment"):
			files = [f.__code__.co_filename for f in layers(getattr(task_api, fn)) if hasattr(f, "__code__")]
			self.assertTrue(any(f.endswith("rate_limiter.py") for f in files), (fn, files))

	def test_patch_runs_twice_safely(self):
		from anant.patches.v2_0 import reports_and_email_notifications

		reports_and_email_notifications.execute()
		reports_and_email_notifications.execute()
		self.assertFalse(frappe.db.exists("Page", "anant-reports"))
		self.assertTrue(frappe.db.get_single_value("Anant Settings", "email_notifications"))


class TestConnectedAppsRccAndEps(AnantTestCase):
	"""Techo RCC and Techo EPS: the shared connected-apps convention and what Anant gives each."""

	def _linked(self, *apps):
		from anant.services import connected_apps

		return patch.object(connected_apps, "linked", lambda app: app in apps)

	def test_every_app_has_a_switch_and_a_status(self):
		from anant.services import connected_apps

		meta = frappe.get_meta("Anant Settings")
		for switch, _label in connected_apps.CONNECTED_APPS.values():
			self.assertTrue(meta.has_field(switch), switch)
			self.assertEqual(meta.get_field(switch).default, "1", switch)
		rows = {r["app"]: r for r in connected_apps.status()}
		self.assertEqual(set(rows), {"techo_solar", "resource_control_centre", "techo_eps"})
		# none of them is installed on the test site, so nothing is linked
		self.assertFalse(any(r["linked"] for r in rows.values()))

	def test_a_link_needs_both_sides(self):
		from anant.services import connected_apps

		with patch.object(connected_apps, "_installed", lambda app: True):
			frappe.db.set_single_value("Anant Settings", "sync_techo_eps", 1)
			frappe.clear_cache(doctype="Anant Settings")
			with patch.object(connected_apps, "_other", lambda app, name: (lambda me: me == "anant")):
				self.assertTrue(connected_apps.linked("techo_eps"))
			with patch.object(connected_apps, "_other", lambda app, name: (lambda me: False)):
				self.assertFalse(connected_apps.linked("techo_eps"))
			# an app without the convention yet: Anant's switch decides
			with patch.object(connected_apps, "_other", lambda app, name: None):
				self.assertTrue(connected_apps.linked("techo_eps"))

	def test_installing_an_app_later_catches_up(self):
		from anant.services import connected_apps

		with patch.object(frappe, "enqueue") as enqueue:
			connected_apps.after_app_install("resource_control_centre")
			connected_apps.after_app_install("some_other_app")
		self.assertEqual(enqueue.call_count, 1)
		self.assertEqual(enqueue.call_args.kwargs["apps"], ["resource_control_centre"])

	def _card(self, **values):
		from anant.services import connected_apps

		user = self.make_supplier_login()
		card = {
			"source_app": "techo_solar",
			"source_doctype": "Project",
			"source_name": self.project_for_cards(),
			"severity": "INFO",
			"category": "100%_Pack",
			"headline": "Flash test uploaded",
			"details": "<img src=x onerror=alert(1)>",
			"assigned_roles": ["Anant Quality Manager"],
			**values,
		}
		frappe.set_user(user)
		try:
			return connected_apps.receive_exception_card(card)
		finally:
			frappe.set_user("Administrator")

	def make_supplier_login(self):
		email = "anant.supplier@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Supplier", "send_welcome_email": 0, "user_type": "Website User"}
			).insert(ignore_permissions=True)
		return email

	def project_for_cards(self):
		name = frappe.db.get_value("Project", {"project_name": "_Anant Cards"})
		return name or frappe.get_doc(
			{"doctype": "Project", "project_name": "_Anant Cards", "company": frappe.db.get_value("Company", {})}
		).insert(ignore_permissions=True).name

	def test_alerts_on_one_record_are_all_kept(self):
		with self._linked("techo_solar"):
			first = self._card()
			again = self._card()
			second = self._card(headline="Drum sheet uploaded", severity="RED")
			other = self._card(category="100% Pack")
		self.assertEqual((first["deduped"], again["deduped"], second["deduped"]), (False, True, False))
		self.assertEqual(first["todo"], second["todo"])
		self.assertNotEqual(first["todo"], other["todo"])
		todo = frappe.get_doc("ToDo", first["todo"])
		self.assertIn("Flash test uploaded", todo.description)
		self.assertIn("Drum sheet uploaded", todo.description)
		self.assertNotIn("<img", todo.description)
		self.assertEqual(todo.priority, "High")
		self.assertIn(u("qm"), first["notified"])
		self.assertTrue(frappe.db.exists("Anant Activity", {"reference_name": todo.reference_name}))

	def test_an_alert_nobody_holds_the_role_for_goes_to_administrator(self):
		with self._linked("techo_solar"):
			made = self._card(category="Nobody", assigned_roles=["No Such Role"])
		self.assertEqual(frappe.db.get_value("ToDo", made["todo"], "allocated_to"), "Administrator")

	def test_an_alert_is_kept_when_the_link_is_off(self):
		with self._linked():
			made = self._card()
		self.assertTrue(frappe.db.exists("ToDo", made["todo"]))
		self.assertEqual(made["notified"], [])

	def test_an_alert_about_a_task_adds_nobody_to_its_team(self):
		from anant.services import connected_apps

		task = self.make_task()
		other = self.make_task()
		card = {"source_app": "techo_solar", "source_doctype": "Task", "category": "Delay", "assigned_user": u("pm")}
		with self._linked("techo_solar"):
			made = connected_apps.receive_exception_card({**card, "source_name": task.name})
			again = connected_apps.receive_exception_card({**card, "source_name": task.name})
			another = connected_apps.receive_exception_card({**card, "source_name": other.name})
		self.assertEqual(connected_apps.team_members(task.name), [u("owner")])
		self.assertEqual(made["todo"], again["todo"])
		self.assertNotEqual(made["todo"], another["todo"])
		self.assertIn(task.name, frappe.db.get_value("ToDo", made["todo"], "description"))

	def test_alerts_stay_within_the_project(self):
		project = self.project_for_cards()
		elsewhere = frappe.get_doc(
			{"doctype": "Project", "project_name": "_Anant Elsewhere", "company": frappe.db.get_value("Company", {})}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "User Permission", "user": u("qm"), "allow": "Project", "for_value": elsewhere.name}
		).insert(ignore_permissions=True)
		clear_cache()
		with self._linked("techo_solar"):
			made = self._card(project=project)
		self.assertNotIn(u("qm"), made["notified"])

	def test_rule_catalogue_needs_access_to_rules(self):
		from anant.anant.doctype.anant_rule.anant_rule import get_catalogue

		frappe.set_user(self.make_supplier_login())
		self.assertRaises(frappe.PermissionError, get_catalogue)
		frappe.set_user(u("owner"))
		self.assertTrue(get_catalogue())

	def test_planned_people_join_the_team(self):
		from anant.services import connected_apps

		task = self.make_task()
		with self._linked("resource_control_centre"):
			added = connected_apps.add_planned_people("resource_control_centre", task.name, [u("helper"), u("helper"), "Guest"])
			again = connected_apps.add_planned_people("resource_control_centre", task.name, [u("helper")])
		self.assertEqual(added, [u("helper")])
		self.assertEqual(again, [])
		task.reload()
		row = next(r for r in task.anant_team if r.user == u("helper"))
		self.assertEqual((row.member_role, row.share, row.joined_via), ("Contributor", 0, "Planned"))
		self.assertEqual(team.task_owner(task), u("owner"))  # the owner keeps the whole share
		self.assertTrue(
			frappe.db.exists("Anant Activity", {"task": task.name, "activity_type": connected_apps.ACTIVITY_TYPE})
		)
		# switched off: nothing changes
		other = self.make_task()
		self.assertEqual(connected_apps.add_planned_people("resource_control_centre", other.name, [u("helper")]), [])

	def test_workload_and_task_status_for_rcc(self):
		from anant.services import connected_apps

		late = self.make_task(helpers=("helper",))
		frappe.db.set_value("Task", late.name, "exp_end_date", add_days(today(), -2))
		counts = connected_apps.open_tasks_by_user([u("helper"), u("pm")])
		self.assertGreaterEqual(counts[u("helper")], 1)
		self.assertEqual(counts[u("pm")], 0)
		ahead = connected_apps.open_tasks_by_user([u("helper")], start=add_days(today(), 30))
		self.assertLess(ahead[u("helper")], counts[u("helper")])
		summary = connected_apps.task_summary([late.name])[late.name]
		self.assertTrue(summary["late"])
		self.assertEqual(summary["owner"], u("owner"))
		# RCC issues: nothing to show while RCC's Issue table is not on the site
		with self._linked("resource_control_centre"):
			self.assertEqual(connected_apps.rcc_issue_alerts(late), [])

	def test_eps_presets_point_at_the_team_table(self):
		from anant.services import connected_apps

		(preset,) = connected_apps.eps_presets()
		table = frappe.get_meta("Task").get_field(preset["share_table"])
		self.assertEqual(table.options, "Anant Task Member")
		self.assertTrue(frappe.get_meta("Anant Task Member").has_field(preset["share_column"]))
		task = self.make_task(helpers=("helper",))
		self.assertEqual(connected_apps.team_members(task.name), [u("owner"), u("helper")])

	def test_points_come_from_eps_only_when_linked(self):
		from anant.services import connected_apps

		task = self.make_task()
		fake = {"additional_points": 5, "earned": 12, "project_remaining": 80}
		self.assertIsNone(connected_apps.eps_points(task=task))
		with self._linked("techo_eps"), patch.object(connected_apps, "_other", lambda app, name: (lambda *a: fake)):
			self.assertEqual(connected_apps.eps_points(task=task), fake)

	def test_quality_marks_are_stamped_when_done_and_cannot_be_set_by_hand(self):
		from anant.services import quality_marks

		task = self.make_task()
		task = self.act("owner", task, "Start")
		task = self.act("owner", task, "Submit for Review")
		frappe.set_user(u("pm"))
		reviews.decide(reviews.open_round(task.name), "Approved", "")
		frappe.set_user("Administrator")
		marks = quality_marks.marks(task.name, 0, add_days(today(), -3), None)
		self.assertEqual(set(marks), set(quality_marks.MARKS))
		first = {f: marks[f] for f in ("anant_first_pass", "anant_days_late", "anant_inspections_first_pass")}
		self.assertEqual(first, {"anant_first_pass": 1, "anant_days_late": 3, "anant_inspections_first_pass": 0})
		doc = frappe.get_doc("Task", task.name)
		quality_marks.stamp(doc, None, "In review", "Done")
		self.assertEqual(doc.anant_first_pass, 1)
		# staying Done: a value typed in is put back
		before = frappe._dict(doc.as_dict())
		doc.anant_first_pass, doc.anant_days_late = 0, 99
		quality_marks.stamp(doc, before, "Done", "Done")
		self.assertEqual((doc.anant_first_pass, doc.anant_days_late), (1, before.anant_days_late))
		# reopened: cleared
		quality_marks.stamp(doc, before, "Done", "In progress")
		self.assertEqual((doc.anant_first_pass, doc.anant_days_late, doc.anant_inspections_first_pass), (0, 0, 0))

	def test_settings_endpoints_need_setup(self):
		from anant.api.settings import connected_apps as status_endpoint
		from anant.api.settings import sync_connected_apps

		for user in (u("owner"), u("pm")):
			frappe.set_user(user)
			self.assertRaises(frappe.PermissionError, status_endpoint)
			self.assertRaises(frappe.PermissionError, sync_connected_apps)
		frappe.set_user("Administrator")
		self.assertEqual(len(status_endpoint()), 3)
		self.assertEqual(sync_connected_apps(), [])  # nothing installed, nothing to sync

	def test_patch_runs_twice_safely(self):
		from anant.patches.v2_0 import connect_rcc_and_eps

		connect_rcc_and_eps.execute()
		connect_rcc_and_eps.execute()
		self.assertTrue(frappe.get_meta("Task").has_field("anant_first_pass"))

	def test_a_failed_write_from_a_connected_app_leaves_nothing(self):
		from anant.services import connected_apps

		task = self.make_task()
		before = len(task.anant_team)

		def breaks(app, task_name, users, reference=None):
			doc = frappe.get_doc("Task", task_name)
			team.add_member(doc, u("helper"), member_role=team.HELPER, share=0, via="Planned")
			doc.save(ignore_permissions=True)
			raise RuntimeError("a bug half way")

		with patch.object(connected_apps, "_add_planned_people", breaks):
			self.assertRaises(
				RuntimeError, connected_apps.add_planned_people, "resource_control_centre", task.name, [u("helper")]
			)
		task.reload()
		self.assertEqual(len(task.anant_team), before)  # the half-made row was rolled back

	def test_status_shows_the_other_apps_last_catch_up(self):
		from anant.services import connected_apps

		record = {"by": "Techo Solar", "on": "2026-12-21 16:00:00", "made": {"Anant tasks": 4}}
		with (
			patch.object(connected_apps, "_installed", lambda app: app == "techo_solar"),
			patch.object(connected_apps, "_other", lambda app, name: (lambda me: record) if name == "last_catch_up" else None),
		):
			rows = {r["app"]: r for r in connected_apps.status()}
		self.assertEqual(rows["techo_solar"]["catch_ups"], [record])
		self.assertEqual(rows["techo_eps"]["catch_ups"], [])
		self.assertIsNone(connected_apps.last_catch_up("techo_solar"))  # Anant copies nothing in

	def test_switching_a_link_back_on_catches_up(self):

		settings = frappe.get_single("Anant Settings")
		settings.sync_techo_eps = 0
		settings.save()
		settings.sync_techo_eps = 1
		with self._linked("techo_eps"), patch.object(frappe, "enqueue") as enqueue:
			settings.save()
		self.assertEqual(enqueue.call_args.kwargs["apps"], ["techo_eps"])
		with self._linked("techo_eps"), patch.object(frappe, "enqueue") as enqueue:
			settings.save()  # no switch changed
		enqueue.assert_not_called()


class TestReviewFixes(AnantTestCase):
	"""End-to-end tests for the 12 edge-case fixes across workflows, reviews, inspections, requests, reports and connected apps."""

	def test_delegate_cannot_act_at_second_level_for_same_boss(self):
		from anant.services.access import clear_delegation_cache

		# A delegate covering for someone who already acted at level 1 cannot act for them at level 2
		row_l1 = frappe._dict(workflow_state="Tech Lead review", review_level=1, level_label="Tech Lead review")
		row_l2 = frappe._dict(workflow_state="PM approval", review_level=2, level_label="PM approval")
		rnd = frappe._dict(
			steps=[
				frappe._dict(
					level=1,
					level_label="Tech Lead review",
					outcome="Recommended approval",
					by_user=u("pm"),
					acting_for=None,
				)
			]
		)
		self.assertRaises(frappe.PermissionError, levels.check_one_level, rnd, row_l2, u("reviewer"), u("pm"))
		# And if the delegate acted at level 1 for the boss, the boss cannot act at level 2 either
		rnd_delegated = frappe._dict(
			steps=[
				frappe._dict(
					level=1,
					level_label="Tech Lead review",
					outcome="Recommended approval",
					by_user=u("reviewer"),
					acting_for=u("pm"),
				)
			]
		)
		self.assertRaises(frappe.PermissionError, levels.check_one_level, rnd_delegated, row_l2, u("pm"), None)
		# Same level is still allowed (not a second level)
		levels.check_one_level(rnd, row_l1, u("reviewer"), u("pm"))
		clear_delegation_cache()

	def test_direct_workflow_state_save_cannot_bypass_transition_roles(self):
		task = self.make_task()
		self.act("owner", task, "Start")
		self.act("owner", task, "Submit for Review")
		# Move directly to a state with no valid transition from Pending Review (To Do) as PM
		frappe.set_user(u("pm"))
		doc = frappe.get_doc("Task", task.name)
		doc.workflow_state = "To Do"
		self.assertRaises(frappe.PermissionError, doc.save)
		frappe.set_user("Administrator")

	def test_connected_apps_two_way_link_and_per_app_job_id(self):
		from anant.services import connected_apps

		# When the other app switches its link off, save_task and site_alerts both stop
		with (
			techo_solar_sync(on=1) as ca,
			patch.object(ca, "_other", lambda app, name: (lambda me: False) if name == "sync_on" else None),
		):
			self.assertIsNone(ca.save_task("techo_solar", {"subject": "Blocked"}, owner=u("owner")))
			task = frappe._dict(name="T-1", techo_site="SITE-1")
			self.assertEqual(ca.site_alerts(task), [])

		# Switching on two apps in separate saves uses distinct job IDs so neither is deduplicated away
		settings = frappe.get_single("Anant Settings")
		settings.sync_techo_eps = 0
		settings.sync_rcc = 0
		settings.save()
		settings.sync_techo_eps = 1
		settings.sync_rcc = 1
		with (
			patch.object(connected_apps, "linked", lambda app: app in ("techo_eps", "resource_control_centre")),
			patch.object(frappe, "enqueue") as enqueue,
		):
			settings.save()
		job_ids = {call.kwargs["job_id"] for call in enqueue.call_args_list}
		self.assertEqual(
			job_ids,
			{"anant_catch_up_switched_on_techo_eps", "anant_catch_up_switched_on_resource_control_centre"},
		)

	def test_postponed_check_blocks_duplicates_and_planned_blocks_stop_work(self):
		task = self.make_task()
		qc = checks.plan_check(task, "Test panel check")
		checks.open_check(qc)
		frappe.set_user(u("qi"))
		checks.postpone(qc.doctype, qc.name, add_days(today(), 2), "Waiting for gauge")
		frappe.set_user("Administrator")
		# Duplicate planned check is blocked while an existing check is Postponed
		self.assertRaises(frappe.ValidationError, checks.plan_check, task, "Test panel check")

		# Planned safety inspection cannot stop work before it is opened
		sc = checks.plan_check(task, "Test height check")
		frappe.set_user(u("so"))
		self.assertRaises(frappe.ValidationError, checks.stop_work, sc.name, "Not open yet")
		frappe.set_user("Administrator")

	def test_zero_bounds_keep_numeric_inspection_criteria(self):
		from anant.services import templates

		zero_range = templates.range_criteria(0, 0)
		self.assertEqual(zero_range["numeric"], 1)
		self.assertEqual((zero_range["min_value"], zero_range["max_value"]), (0.0, 0.0))

		zero_min = templates.range_criteria(0, None)
		self.assertEqual(zero_min["numeric"], 1)
		self.assertEqual(zero_min["formula_based_criteria"], 1)
		self.assertIn("reading_1 >= 0", zero_min["acceptance_formula"])

		# Empty max stored as 0 with positive min still becomes a lower-bound formula
		pos_min = templates.range_criteria(5, 0)
		self.assertEqual(pos_min["formula_based_criteria"], 1)
		self.assertIn("reading_1 >= 5", pos_min["acceptance_formula"])

	def test_manager_handover_withdraw_belongs_to_nominator(self):
		task = self.make_task()
		frappe.set_user(u("pm"))
		ho = requests.start_handover(task.name, "Hand over", "Reassigning", u("helper"))
		# The outgoing owner cannot cancel a manager-nominated handover
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, requests.withdraw, "Anant Handover", ho.name)
		# The nominating manager can withdraw it
		frappe.set_user(u("pm"))
		doc = requests.withdraw("Anant Handover", ho.name)
		self.assertEqual(doc.status, "Withdrawn")
		frappe.set_user("Administrator")

	def test_collaboration_cannot_be_accepted_on_closed_task(self):
		task = self.make_task()
		frappe.set_user(u("owner"))
		req = requests.ask_for_help(task.name, u("helper"), "Need wiring help", share_offered=20)
		frappe.set_user("Administrator")
		frappe.db.set_value("Task", task.name, {"anant_stage": "Done", "status": "Completed"}, update_modified=False)
		frappe.set_user(u("helper"))
		self.assertRaises(frappe.ValidationError, requests.respond_help, req.name, True)
		frappe.set_user("Administrator")
		req.reload()
		self.assertEqual(req.status, "Waiting for answer")

	def test_extension_flow_named_user_respects_company_condition(self):
		from anant.services import extension_flow

		wf = frappe._dict(
			transitions=[
				frappe.get_doc(
					{
						"doctype": "Workflow Transition",
						"state": "Waiting for approval",
						"action": "Approve",
						"allowed": "Desk User",
						"condition": f"doc.company == \"Company A\" and frappe.session.user == {u('pm')!r}",
					}
				)
			]
		)
		with patch.object(extension_flow, "workflow", return_value=wf):
			ext = {"doctype": "Anant Deadline Extension", "workflow_state": "Waiting for approval"}
			for_a = extension_flow.users_who_can_act(frappe.get_doc({**ext, "company": "Company A"}))
			for_b = extension_flow.users_who_can_act(frappe.get_doc({**ext, "company": "Company B"}))
		self.assertIn(u("pm"), for_a)
		self.assertNotIn(u("pm"), for_b)

	def test_reports_keep_company_filter_for_multi_company_users(self):
		from anant.api import home

		with (
			patch.object(home, "_visible_companies", return_value=["Company A", "Company B"]),
			patch.object(home, "_visible_projects", return_value=None),
			patch.object(frappe, "get_all", return_value=[]) as get_all,
		):
			home._team_tasks(extra_filters={"company": "Company A"}, whole_period=True)
			self.assertEqual(get_all.call_args_list[0].kwargs["filters"]["company"], "Company A")
			self.assertRaises(
				frappe.PermissionError,
				home._team_tasks,
				extra_filters={"company": "Company C"},
				whole_period=True,
			)


class TestProjectTasks(AnantTestCase):
	"""A project of its own for each test, and tasks in it."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.company = frappe.get_all("Company", pluck="name", order_by="creation asc", limit=1)[0]
		self.project = self.new_project()

	def new_project(self):
		return (
			frappe.get_doc(
				{"doctype": "Project", "project_name": f"Anant v2.1 {frappe.generate_hash(length=6)}", "company": self.company}
			)
			.insert()
			.name
		)

	def task_in(self, project, **values):
		"""A task of the owner in `project`."""
		frappe.set_user("Administrator")
		team = [{"user": u("owner"), "member_role": "Owner", "share": 100}]
		return frappe.get_doc(
			{"doctype": "Task", "subject": "Anant v2.1 test", "project": project, "anant_team": team, **values}
		).insert()


class TestAnantV21Features(TestProjectTasks):
	"""Phase 1 performance telemetry, cascade impact, Smart Focus ranking, and cross-project load."""

	def test_baseline_freezes_and_survives_extension(self):
		from frappe.utils import add_days, getdate, today

		orig = add_days(today(), 5)
		new_due = add_days(today(), 10)
		frappe.set_user(u("pm"))
		task = self.task_in(self.project, exp_end_date=orig)
		self.assertEqual(str(task.anant_original_end_date), str(orig))

		frappe.set_user(u("owner"))
		from anant.services import requests

		ext = requests.request_extension(task.name, new_due, "Vendor delivery delay")
		frappe.set_user(u("pm"))
		requests.decide_extension(ext.name, True, "Approved")
		task.reload()
		self.assertEqual(str(getdate(task.exp_end_date)), str(new_due))
		self.assertEqual(str(task.anant_original_end_date), str(orig))

	def test_quality_marks_stamps_phase1_metrics_on_done(self):
		from frappe.utils import add_days, today

		from anant.services import quality_marks

		due = add_days(today(), 4)
		frappe.set_user(u("pm"))
		task = self.task_in(self.project, exp_end_date=due)
		frappe.db.set_value("Task", task.name, {"expected_time": 8.0, "actual_time": 6.0}, update_modified=False)
		vals = quality_marks.marks(
			task.name,
			rework_count=0,
			due=due,
			completed_on=today(),
			expected_time=8.0,
			actual_time=6.0,
		)
		self.assertEqual(vals["anant_days_early"], 4)
		self.assertEqual(vals["anant_days_late"], 0)
		self.assertEqual(vals["anant_effort_ratio"], 0.75)
		self.assertEqual(vals["anant_extension_days_total"], 0)

	def test_cascade_impact_propagates_slack_and_handles_cycles(self):
		from frappe.utils import add_days, today

		from anant.services import extension_rules

		frappe.set_user(u("pm"))
		t1 = self.task_in(self.project, exp_end_date=add_days(today(), 3))
		t2 = self.task_in(self.project, exp_end_date=add_days(today(), 6))
		t2.exp_start_date = add_days(today(), 4)
		t2.is_milestone = 1
		t2.append("depends_on", {"task": t1.name})
		t2.save()
		# a cycle (t1 -> t2 -> t1), written straight to the table: saving one is refused by ERPNext
		frappe.get_doc(
			{"doctype": "Task Depends On", "parent": t1.name, "parenttype": "Task", "parentfield": "depends_on", "task": t2.name}
		).db_insert()

		impact = extension_rules.cascade_impact(t1.name, 4)
		self.assertEqual(impact["affected_count"], 1)
		self.assertEqual(impact["max_slip_days"], 4)
		self.assertEqual((impact["milestone_count"], len(impact["milestones_affected"])), (1, 1))
		self.assertEqual(impact["milestones_affected"][0]["name"], t2.name)

	def test_focus_today_ranks_unblocked_overdue_and_blocking_first(self):
		from frappe.utils import add_days, today

		from anant.services import focus

		items = [
			frappe._dict(
				name="T-BLOCKED",
				subject="Blocked overdue",
				project="P1",
				anant_stage="Not started",
				exp_end_date=add_days(today(), -5),
				priority="Urgent",
				blocked_by=[{"task": "T-PRED"}],
				needed_by=[],
				is_closed=False,
			),
			frappe._dict(
				name="T-URGENT",
				subject="Overdue blocker",
				project="P1",
				anant_stage="In progress",
				exp_end_date=add_days(today(), -2),
				priority="High",
				blocked_by=[],
				needed_by=[{"task": "T-NEXT"}],
				is_closed=False,
			),
			frappe._dict(
				name="T-LATER",
				subject="Future task",
				project="P2",
				anant_stage="Not started",
				exp_end_date=add_days(today(), 15),
				priority="Low",
				blocked_by=[],
				needed_by=[],
				is_closed=False,
			),
		]
		ranked = focus.focus_today(items, limit=5)
		self.assertEqual([r["name"] for r in ranked], ["T-URGENT", "T-LATER", "T-BLOCKED"])

	def test_cross_project_load_counts_across_projects(self):
		from anant.services import focus

		frappe.set_user(u("pm"))
		self.task_in(self.project)
		self.task_in(self.new_project())
		loads = focus.cross_project_load([u("owner")])
		self.assertGreaterEqual(loads[u("owner")]["global_open"], 2)
		self.assertGreaterEqual(loads[u("owner")]["active_projects"], 2)
		self.assertIn(loads[u("owner")]["load_level"], ("Light", "Balanced", "Heavy", "Overloaded"))

	def test_universal_connected_apps_hook_registry_and_alerts(self):
		from anant.services import connected_apps

		# built the way Frappe loads hooks.py, which puts every value in a list
		loaded = {}
		frappe.append_hook(
			loaded,
			"anant_connected_apps",
			{"my_custom_erp": {"label": "Custom Industry App"}, "switched_app": {"label": "Switched", "switch": "sync_rcc"}},
		)
		custom_hooks = loaded["anant_connected_apps"]
		with (
			patch.object(frappe, "get_hooks", side_effect=lambda k: custom_hooks if k == "anant_connected_apps" else []),
			patch.object(connected_apps, "_installed", lambda app: app == "my_custom_erp"),
			patch.object(connected_apps, "_other", lambda app, name: None),
		):
			reg = connected_apps.registry()
			self.assertEqual(reg["my_custom_erp"], (None, "Custom Industry App"))
			self.assertEqual(reg["switched_app"], ("sync_rcc", "Switched"))
			self.assertIn("techo_solar", reg)
			self.assertIn("resource_control_centre", reg)
			self.assertTrue(connected_apps.linked("my_custom_erp"))
			self.assertEqual(connected_apps.app_label("my_custom_erp"), "Custom Industry App")

	def test_allow_unassigned_flag_permits_insert_but_blocks_start(self):
		frappe.set_user("Administrator")
		t = frappe.new_doc("Task")
		t.project = self.project
		t.subject = "Planned unassigned task"
		t.flags.anant_allow_unassigned = True
		t.insert(ignore_permissions=True)
		self.assertEqual(t.anant_stage, "Not started")
		self.assertEqual(len(t.get("anant_team") or []), 0)

	def test_cascade_counts_only_added_delay_and_longest_path(self):
		from frappe.utils import getdate

		from anant.services import extension_rules

		def task(name, start, end):
			return frappe._dict(
				name=name,
				subject=name,
				anant_stage="Not started",
				status="Open",
				exp_start_date=add_days(getdate("2027-01-01"), start),
				exp_end_date=add_days(getdate("2027-01-01"), end),
			)

		def slips(tasks, adj, days):
			graph = {"info": {t.name: t for t in tasks}, "adj": adj}
			return {r["name"]: r["slip_days"] for r in extension_rules.cascade_impact("A", days, graph=graph)["tasks"]}

		# B already overlaps A by 8 days: one more day for A delays B by one day, not nine
		self.assertEqual(slips([task("A", 0, 10), task("B", 2, 12)], {"A": ["B"]}, 1), {"B": 1})
		# B is reached early with a short delay, then through C with a longer one that D must get too
		tasks = [task("A", 0, 10), task("B", 18, 20), task("C", 11, 18), task("D", 21, 30)]
		adj = {"A": ["B", "C"], "C": ["B"], "B": ["D"]}
		self.assertEqual(slips(tasks, adj, 10), {"B": 10, "C": 10, "D": 10})
		# tasks that depend on each other in a circle still end
		adj["D"] = ["C", "A"]
		self.assertEqual(slips(tasks, adj, 10)["D"], 10)
		# the free day between A and B is used up first
		self.assertEqual(slips([task("A", 0, 10), task("B", 12, 14)], {"A": ["B"]}, 3), {"B": 2})

	def test_schedule_impact_matches_what_approval_does(self):
		"""Even one day more delays a task that starts the day after this one ends, and the number
		shown is the number of days ERPNext moves it by when the extension is approved."""
		from anant.services import extension_rules

		for days in (1, 3):
			frappe.set_user("Administrator")
			first = self.task_in(self.project, exp_start_date=today(), exp_end_date=add_days(today(), 5))
			follower = self.task_in(
				self.project,
				exp_start_date=add_days(today(), 6),
				exp_end_date=add_days(today(), 8),
				depends_on=[{"task": first.name}],
			)
			impact = extension_rules.cascade_impact(first.name, days)
			self.assertEqual((impact["affected_count"], impact["max_slip_days"]), (1, days))
			frappe.set_user(u("owner"))
			ext = requests.request_extension(first.name, add_days(today(), 5 + days), "Late delivery")
			frappe.set_user(u("pm"))
			requests.decide_extension(ext.name, True)
			start = getdate(frappe.db.get_value("Task", follower.name, "exp_start_date"))
			self.assertEqual(start, getdate(add_days(today(), 6 + days)))

	def test_schedule_impact_names_only_tasks_the_user_may_see(self):
		from anant.services import extension_rules

		first = self.task_in(self.project, exp_end_date=add_days(today(), 5))
		self.task_in(
			self.project,
			exp_start_date=add_days(today(), 6),
			exp_end_date=add_days(today(), 8),
			is_milestone=1,
			depends_on=[{"task": first.name}],
		)
		with patch("anant.services.access.user_can_access_project", return_value=False):
			impact = extension_rules.cascade_impact(first.name, 2)
		self.assertEqual((impact["affected_count"], impact["milestone_count"]), (1, 1))
		self.assertEqual((impact["tasks"], impact["milestones_affected"]), ([], []))

	def test_blank_stored_limits_are_not_a_range(self):
		from anant.services import templates

		def point(low, high):
			row = templates.point_row({"check_point": "Test point", "answer_type": "Reading", "min_value": low, "max_value": high})
			return row["numeric"], row.get("min_value"), row.get("max_value")

		self.assertEqual(point(0.0, 0.0), (0, None, None))
		self.assertEqual(point(0, 5), (1, 0, 5))
		self.assertEqual(point(-5, 0), (1, -5, 0))
		self.assertEqual(point(None, 0)[0], 1)  # at most 0, given on its own, is a limit

	def test_stage_hours_leave_out_nights_and_holidays(self):
		from datetime import datetime, timedelta

		from anant.services import quality_marks, sla

		default = quality_marks._working_hours(None)  # Anant's own agreement runs around the clock
		self.assertEqual(default, dict.fromkeys(range(7), quality_marks.DEFAULT_DAY))
		# Monday 17:00 to Wednesday 10:00: 1 hour, a 9 hour day, 1 hour
		start, end = datetime(2027, 1, 4, 17), datetime(2027, 1, 6, 10)
		self.assertEqual(quality_marks._working_seconds(start, end, set(), default) / 3600, 11)
		self.assertEqual(quality_marks._working_seconds(start, end, {datetime(2027, 1, 5).date()}, default) / 3600, 2)

		# working days and hours set in the Service Level Agreement are used
		rows = [frappe._dict(workday="Monday", start_time=timedelta(hours=10), end_time=timedelta(hours=19))]
		with patch.object(sla, "agreement", return_value="SLA"), patch.object(frappe, "get_all", return_value=rows):
			custom = quality_marks._working_hours("Company A")
		self.assertEqual(quality_marks._working_seconds(start, end, set(), custom) / 3600, 2)

	def test_stored_values_are_shown_in_professional_words(self):
		"""Statuses and options keep their stored values; translations/en.csv holds the words people see."""
		import csv
		import re

		app = frappe.get_app_path("anant")
		with open(frappe.get_app_path("anant", "translations", "en.csv"), encoding="utf-8") as f:
			words = {row[0]: row[1] for row in csv.reader(f) if row}
		self.assertEqual(frappe._("Leave this task", lang="en"), "Task Exit")
		self.assertEqual(frappe._("Sent back", lang="en"), "Returned for Amendment")
		source = ""
		for folder, _dirs, files in os.walk(app):
			if any(part in folder for part in ("translations", "dist", "node_modules", "tests")):
				continue
			for name in files:
				if name.endswith((".py", ".js", ".json")):
					with open(os.path.join(folder, name), encoding="utf-8") as f:
						source += f.read()
		for old, new in words.items():
			# a translation applies to the whole desk, so never one common word
			self.assertIn(" ", old, "single words are shared with the rest of the desk")
			self.assertIn(old, source, "nothing in Anant uses these words any more")
			self.assertEqual(re.findall(r"\{\d\}", old), re.findall(r"\{\d\}", new), old)

class TestAnantQAPWorkflow(TestProjectTasks):
	"""QAP lifecycle: Excel/CSV import -> revision loop -> template conversion -> multi-party sign-off."""

	def test_parse_qap_csv_and_xlsx_rows(self):
		import io

		import openpyxl

		from anant.services import qap

		csv_bytes = qap.sample_csv_content().encode("utf-8")
		rows, warnings = qap.parse_qap_rows(csv_bytes, "vendor_qap.csv")
		self.assertEqual(len(rows), 2)
		self.assertEqual(warnings, [])
		self.assertEqual(rows[0]["answer_type"], "Yes or no")
		self.assertEqual(rows[1]["inspection_level"], "Hold")
		self.assertEqual(rows[1]["verifying_party"], "Joint (Own + Customer + TPI)")
		self.assertEqual(rows[1]["min_value"], 100.0)

		wb = openpyxl.Workbook()
		ws = wb.active
		ws.append(["Parameter", "Answer Type", "Min", "Max", "Unit", "H/W/R", "Witness Party"])
		ws.append(["Torque check", "Reading", 45, 55, "Nm", "H", "Third Party"])
		ws.append(["Earthing continuity", "Yes/No", "", "", "", "W", "Own + Customer"])
		buf = io.BytesIO()
		wb.save(buf)
		xrows, xwarn = qap.parse_qap_rows(buf.getvalue(), "vendor_qap.xlsx")
		self.assertEqual(len(xrows), 2)
		self.assertEqual(xwarn, [])
		self.assertEqual(xrows[0]["inspection_level"], "Hold")
		self.assertEqual(xrows[0]["verifying_party"], "TPI")
		self.assertEqual(xrows[1]["inspection_level"], "Witness")
		self.assertEqual(xrows[1]["verifying_party"], "Joint (Own + Customer)")

	def test_qap_approval_auto_converts_template_and_supersedes_revision(self):
		from anant.services import qap

		frappe.set_user(u("pm"))
		plan = frappe.get_doc(
			{
				"doctype": "Quality Plan",
				"plan_title": "Switchgear FAT QAP",
				"source_party": "Vendor",
				"company": self.company,
				"project": self.project,
				"auto_convert_on_approve": 1,
				"points": [
					{
						"check_point": "IR test 5kV",
						"answer_type": "Reading",
						"min_value": 100,
						"unit": "MOhm",
						"required": 1,
						"inspection_level": "Hold",
						"verifying_party": "Joint (Own + Customer + TPI)",
					},
					{
						"check_point": "Nameplate check",
						"answer_type": "Yes or no",
						"expected_value": "Yes",
						"required": 1,
						"inspection_level": "Review",
						"verifying_party": "Own Team",
					},
				],
			}
		).insert(ignore_permissions=True)

		qap.submit_plan(plan.name)
		qap.request_revision(plan.name, "Add HV test clause")
		self.assertEqual(frappe.db.get_value("Quality Plan", plan.name, "status"), "Revision Requested")

		qap.submit_plan(plan.name)
		res = qap.approve_plan(plan.name, "Approved for execution")
		self.assertEqual(res["status"], "Approved")
		self.assertEqual(len(res["templates"]), 1)
		tpl_v0 = res["templates"][0]
		self.assertEqual(frappe.db.get_value("Quality Inspection Template", tpl_v0, "anant_quality_plan"), plan.name)
		self.assertEqual(frappe.db.get_value("Quality Inspection Template", tpl_v0, "anant_disabled"), 0)

		# Create Rev 1 and approve -> old QAP superseded & old template disabled
		rev1 = qap.create_revision(plan.name)
		self.assertEqual(rev1.revision_no, 1)
		self.assertEqual(rev1.supersedes, plan.name)
		qap.submit_plan(rev1.name)
		res1 = qap.approve_plan(rev1.name)
		self.assertEqual(res1["status"], "Approved")
		self.assertEqual(frappe.db.get_value("Quality Plan", plan.name, "status"), "Superseded")
		self.assertEqual(frappe.db.get_value("Quality Inspection Template", tpl_v0, "anant_disabled"), 1)

	def test_multi_party_witness_signoff_gate_on_quality_inspection(self):
		from anant.services import checks, qap

		frappe.set_user(u("pm"))
		plan = frappe.get_doc(
			{
				"doctype": "Quality Plan",
				"plan_title": "TPI Hold QAP",
				"source_party": "Customer",
				"company": self.company,
				"project": self.project,
				"auto_convert_on_approve": 1,
				"points": [
					{
						"check_point": "Hydrostatic pressure test",
						"answer_type": "Reading",
						"min_value": 10,
						"max_value": 15,
						"unit": "bar",
						"required": 1,
						"inspection_level": "Hold",
						"verifying_party": "Joint (Own + TPI)",
					}
				],
			}
		).insert(ignore_permissions=True)
		qap.submit_plan(plan.name)
		res = qap.approve_plan(plan.name)
		tpl_name = res["templates"][0]

		task = self.task_in(self.project)
		# approving the plan was enough: a new task in its project has the inspection planned
		check = frappe.get_doc("Anant Quality Inspection", {"task": task.name, "template": tpl_name})
		checks.open_check(check, inspector=u("qi"))
		check.reload()
		self.assertEqual(check.qap_reference, plan.name)
		parties = {w.party_type for w in check.witnesses}
		self.assertEqual(parties, {"Own Team", "TPI"})

		# Finishing without witness sign-offs must be blocked
		frappe.set_user(u("qi"))
		with self.assertRaises(frappe.ValidationError):
			checks.save_readings(
				check.doctype,
				check.name,
				[{"idx": 1, "reading": "12.5"}],
				finish=True,
			)

		# Record both required witness sign-offs, then finish succeeds
		checks.sign_off_witness(check.name, "Own Team", "Approved", "Verified at site")
		checks.sign_off_witness(check.name, "TPI", "Approved", "Witnessed by TPI")
		done = checks.save_readings(
			check.doctype,
			check.name,
			[{"idx": 1, "reading": "12.5"}],
			finish=True,
		)
		self.assertEqual(done.status, "Passed")

	# ------------------------------------------------------------ what the plan's rules reach

	def plan(self, **values):
		point = {"check_point": f"Point {frappe.generate_hash(length=6)}", "answer_type": "Yes or no", "expected_value": "Yes"}
		return frappe.get_doc(
			{
				"doctype": "Quality Plan",
				"plan_title": "Test QAP",
				"company": self.company,
				"project": self.project,
				"points": [{**point, **values.pop("point", {})}],
				**values,
			}
		).insert(ignore_permissions=True)

	def approve(self, plan):
		from anant.services import qap

		qap.submit_plan(plan.name)
		return qap.approve_plan(plan.name)["templates"][0]

	def inspections(self, task, **filters):
		return frappe.get_all("Anant Quality Inspection", filters={"task": task, **filters}, pluck="template")

	def test_a_stage_point_reaches_only_that_stage_of_its_own_project(self):
		stage = f"Stage {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Task Type", "__newname": stage, "name": stage}).insert(ignore_permissions=True)
		template = self.approve(self.plan(point={"stage_task_type": stage}))
		self.assertEqual(self.inspections(self.task_in(self.project, type=stage).name), [template])
		self.assertEqual(self.inspections(self.task_in(self.project).name), [], "another stage")
		self.assertEqual(self.inspections(self.task_in(self.new_project(), type=stage).name), [], "another project")

	def test_a_new_revision_replaces_inspections_not_opened_yet(self):
		from anant.services import qap

		task = self.task_in(self.project)
		plan = self.plan(auto_plan_open_tasks=1)
		first = self.approve(plan)
		self.assertEqual(self.inspections(task.name, status="Planned"), [first])
		a, b = qap.create_revision(plan.name), qap.create_revision(plan.name)
		self.assertEqual((a.revision_no, b.revision_no), (1, 2))
		self.approve(a)
		last = self.approve(b)
		self.assertEqual(self.inspections(task.name, status="Planned"), [last])
		status = {n: frappe.db.get_value("Quality Plan", n, "status") for n in (plan.name, a.name, b.name)}
		self.assertEqual(status, {plan.name: "Superseded", a.name: "Superseded", b.name: "Approved"})

	def test_limits_written_in_a_point_do_not_stop_the_approval(self):
		template = self.approve(self.plan(plan_title="Gaps <5 mm", point={"check_point": "Panel gap < 5 mm, torque >= 40 Nm"}))
		names = frappe.get_all("Item Quality Inspection Parameter", filters={"parent": template}, pluck="specification")
		self.assertEqual(names, ["Panel gap less than 5 mm, torque ≥ 40 Nm"])

	# ------------------------------------------------------------ who may do what

	def test_status_cannot_be_set_by_hand(self):
		from anant.services import qap

		plan = self.plan(status="Approved", approved_by=u("pm"))
		self.assertEqual((plan.status, plan.approved_by), ("Draft", None))
		plan.status = "Approved"
		plan.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Quality Plan", plan.name, "status"), "Draft")
		qap.submit_plan(plan.name)
		plan.reload()
		plan.points[0].check_point = "Changed after submission"
		self.assertRaises(frappe.ValidationError, plan.save, ignore_permissions=True)
		qap.approve_plan(plan.name)
		self.assertRaises(frappe.ValidationError, frappe.delete_doc, "Quality Plan", plan.name)

	def test_people_on_the_approval_task_do_not_approve_and_readers_do_not_revise(self):
		from anant.services import qap

		frappe.set_user("Administrator")
		task = self.make_task(owner="pm")
		plan = self.plan(task=task.name)
		qap.submit_plan(plan.name)
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.PermissionError, qap.approve_plan, plan.name)
		frappe.set_user("Administrator")
		qap.approve_plan(plan.name)
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, qap.create_revision, plan.name)

	def test_import_reads_only_files_the_user_may_open(self):
		from anant.services import qap

		frappe.set_user("Administrator")
		content = "Inspection Point,Min\nWall thickness,3 mm\nPaint finish,\n"
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "qap.csv", "content": content, "is_private": 1}
		).insert()
		plan = self.plan()
		frappe.set_user(u("pm"))
		self.assertRaises(frappe.PermissionError, qap.import_points_from_file, plan.name, file.file_url)
		frappe.set_user("Administrator")
		out = qap.import_points_from_file(plan.name, file.file_url)
		self.assertEqual(out["imported"], 2)
		self.assertEqual(len(out["warnings"]), 1, "a limit that is not a number is reported, not read as 0")

	def test_words_in_the_criteria_column_do_not_become_an_expected_reading(self):
		from anant.services import qap

		rows, _warnings = qap.parse_qap_rows(
			"Parameter,Acceptance Criteria,Max\nCable laying,As per approved drawing,\nEarth resistance,,1\n", "q.csv"
		)
		self.assertEqual((rows[0]["answer_type"], rows[0]["expected_value"]), ("Yes or no", "Yes"))
		self.assertEqual(rows[0]["remarks"], "As per approved drawing")
		self.assertEqual((rows[1]["answer_type"], rows[1]["max_value"]), ("Reading", 1))

	# ------------------------------------------------------------ sign-offs

	def test_sign_off_rules(self):
		template = self.approve(self.plan(point={"inspection_level": "Hold", "verifying_party": "Joint (Own + TPI)"}))
		task = self.task_in(self.project)
		check = frappe.get_doc("Anant Quality Inspection", {"task": task.name, "template": template})
		checks.open_check(check, u("qi"))
		frappe.set_user(u("owner"))
		self.assertRaises(frappe.PermissionError, checks.sign_off_witness, check.name, "TPI", "Approved")
		frappe.set_user(u("qi"))
		self.assertRaises(frappe.ValidationError, checks.sign_off_witness, check.name, "TPI", "Rejected")
		row = next(w.name for w in check.witnesses if w.party_type == "TPI")
		checks.sign_off_witness(check.name, "TPI", "Rejected", "Surface rust", representative_name="A. Inspector")
		self.assertRaises(
			frappe.ValidationError, checks.sign_off_witness, check.name, "TPI", "Approved", row_name=row
		)
		done = checks.save_readings(check.doctype, check.name, [{"idx": 1, "reading": "Yes"}], finish=True)
		self.assertEqual(done.status, "Failed")
		action = checks.raise_corrective_action(check.doctype, check.name)
		self.assertIn("Surface rust", action.resolutions[0].problem)
		again = checks.create_recheck(check.doctype, check.name)
		self.assertEqual({w.status for w in again.witnesses}, {"Pending"})
		self.assertEqual(len(again.witnesses), 2)


# ================================================================ the Quality and Safety menu


class TestQualityMenu(AnantTestCase):
	"""Quality Plans sit in the site's Quality menu, which is called Quality and Safety."""

	def setUp(self):
		super().setUp()
		from frappe.desk.doctype.custom_sidebar.address import SidebarAddress

		frappe.db.delete("Custom Sidebar", {"module": "Quality Management"})
		frappe.db.delete("Dock", {"app": "erpnext", "standard": 0})
		frappe.clear_cache()
		self.address = SidebarAddress.of(module="Quality Management")

	def arrange(self):
		from anant.services import quality_menu

		quality_menu.arrange()

	def links(self, user=None):
		from frappe.desk.doctype.custom_sidebar.custom_sidebar import arrangement_of

		return [r["link_to"] for r in arrangement_of(self.address, user) if r.get("link_to") and not r["hidden"]]

	def site_layer(self):
		return frappe.get_doc("Custom Sidebar", {"sidebar": self.address.sidebar, "user": ["in", ["", None]]})

	def dock_title(self):
		from frappe.desk.doctype.dock.dock import resolve_app_dock

		rows = resolve_app_dock("erpnext", upto="site", gated=False)
		return next(r["title"] for r in rows if r["link_to"] == self.address.sidebar), len(rows)

	def add_to_site_menu(self, *doctypes):
		from frappe.desk.doctype.custom_sidebar.custom_sidebar import arrangement_of, write_layer

		rows = [
			{"type": "Link", "link_type": "DocType", "link_to": d, "label": d, "added": 1} for d in doctypes
		]
		write_layer(self.address, None, [*arrangement_of(self.address, None), *rows])

	def test_menu_is_named_and_holds_quality_plans(self):
		entries = self.dock_title()[1]
		self.arrange()
		links = self.links()
		self.assertEqual(links.index("Quality Plan"), links.index("Quality Inspection") + 1)
		self.assertEqual(self.site_layer().label, "Quality and Safety")
		self.assertEqual(self.dock_title(), ("Quality and Safety", entries))
		# ERPNext's own menu is not edited, and Anant's no longer lists the plans
		self.assertEqual(frappe.db.get_value("Sidebar", self.address.sidebar, "title"), "Quality")
		self.assertFalse(
			frappe.db.exists("Sidebar Item", {"parenttype": "Sidebar", "link_to": "Quality Plan"})
		)
		self.arrange()  # nothing doubles
		self.assertEqual(self.links(), links)

	def test_retired_safety_records_leave_the_site_and_personal_menus(self):
		self.add_to_site_menu("Safety Goal", "Safety Procedure", "Safety Feedback", "Safety Action")
		personal = frappe.new_doc("Custom Sidebar")
		personal.update({"sidebar": self.address.sidebar, "user": u("owner")})
		for doctype in ("Safety Goal", "ToDo"):
			personal.append(
				"sidebar_items",
				{"type": "Link", "link_type": "DocType", "link_to": doctype, "label": doctype, "added": 1},
			)
		personal.insert(ignore_permissions=True)
		self.arrange()
		links = self.links()
		self.assertIn("Safety Action", links)
		for doctype in ("Safety Goal", "Safety Procedure", "Safety Feedback"):
			self.assertNotIn(doctype, links)
		personal.reload()
		self.assertEqual([r.link_to for r in personal.sidebar_items], ["ToDo"])

	def test_a_name_the_site_chose_stays(self):
		from frappe.desk.doctype.custom_sidebar.custom_sidebar import write_layer

		write_layer(self.address, None, None, label="QHSE")
		self.arrange()
		self.assertEqual(self.site_layer().label, "QHSE")
		self.assertIn("Quality Plan", self.links())

	def test_another_doctype_called_quality_plan_stops_the_update(self):
		from anant.install import check_quality_plan_name

		check_quality_plan_name()  # Anant's own is fine
		frappe.db.set_value("DocType", "Quality Plan", "module", "Quality Management", update_modified=False)
		try:
			self.assertRaises(frappe.ValidationError, check_quality_plan_name)
		finally:
			frappe.db.set_value("DocType", "Quality Plan", "module", "Anant", update_modified=False)
