"""Tasks made and updated by other apps (services/connected_apps.py).

bench --site <test-site> run-tests --app anant --module anant.tests.test_connected_apps
"""

import frappe
from frappe.tests import IntegrationTestCase

from anant.services import connected_apps
from anant.services.stage_map import state_field

OWNER = "anant.connected.owner@example.com"


class TestConnectedApps(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("User", OWNER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": OWNER,
					"first_name": "Connected",
					"send_welcome_email": 0,
					"roles": [{"role": "Projects User"}],
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", 1)

	def test_switch_is_on_until_turned_off(self):
		frappe.db.sql("delete from tabSingles where doctype='Anant Settings' and field='sync_techo_solar'")
		self.assertTrue(connected_apps.sync_on("techo_solar"))
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", 0)
		self.assertFalse(connected_apps.sync_on("techo_solar"))
		self.assertFalse(connected_apps.sync_on("some_other_app"))

	def test_switched_off_writes_nothing(self):
		frappe.db.set_single_value("Anant Settings", "sync_techo_solar", 0)
		before = frappe.db.count("Task")
		self.assertIsNone(connected_apps.save_task("techo_solar", {"subject": "Off"}, owner=OWNER))
		self.assertEqual(frappe.db.count("Task"), before)

	def test_new_task_gets_owner_and_follows_stage(self):
		name = connected_apps.save_task(
			"techo_solar",
			{"subject": "Made by another app"},
			stage="In progress",
			owner=OWNER,
			note="Techo Solar: PE Approved on Work Item X",
		)
		task = frappe.get_doc("Task", name)
		self.assertEqual([(r.user, r.member_role) for r in task.anant_team], [(OWNER, "Owner")])
		if state_field():
			# an active workflow is never jumped over: the step is only logged
			self.assertEqual(task.status, "Open")
			self.assertTrue(
				frappe.db.exists(
					"Anant Activity", {"task": name, "summary": "Techo Solar: PE Approved on Work Item X"}
				)
			)
		else:
			self.assertEqual(task.status, "Working")
			connected_apps.save_task("techo_solar", {}, task=name, stage="Done")
			self.assertEqual(frappe.db.get_value("Task", name, "status"), "Completed")

	def test_unknown_stage_or_app_refused(self):
		with self.assertRaises(frappe.ValidationError):
			connected_apps.save_task("techo_solar", {"subject": "x"}, stage="Somewhere", owner=OWNER)
		with self.assertRaises(frappe.ValidationError):
			connected_apps.save_task("nobody", {"subject": "x"})

	def test_team_and_state_are_not_taken_from_values(self):
		name = connected_apps.save_task(
			"techo_solar",
			{"subject": "No team from outside", "anant_team": [{"user": "Administrator"}]},
			owner=OWNER,
		)
		task = frappe.get_doc("Task", name)
		self.assertEqual([r.user for r in task.anant_team], [OWNER])
