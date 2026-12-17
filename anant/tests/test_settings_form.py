"""Anant Settings holds what Anant Setup used to: Workflows, Features, Companies and Connections.

bench --site <test-site> run-tests --app anant --module anant.tests.test_settings_form
"""

import frappe
from frappe.tests import IntegrationTestCase

from anant.api import setup


class TestSettingsForm(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_form_has_the_tabs(self):
		meta = frappe.get_meta("Anant Settings")
		tabs = [f.label for f in meta.fields if f.fieldtype == "Tab Break"]
		self.assertEqual(tabs, ["Workflows", "Features", "Companies", "Connections"])
		for field in ("workflows_html", "company_settings_html", "connections_html"):
			self.assertTrue(meta.has_field(field))
		self.assertFalse(meta.has_field("demo_project"))

	def test_setup_page_and_sample_data_are_gone(self):
		self.assertFalse(frappe.db.exists("Page", "anant-setup"))
		for name in ("bring_in_tasks", "create_demo", "delete_demo", "save_features"):
			self.assertFalse(hasattr(setup, name), name)
		self.assertEqual(sorted(setup.state()), ["active_workflow", "needs_review", "workflows"])

	def test_settings_is_home_for_setting_up(self):
		from anant.constants import CAN_SETUP, HOME_BY_ACCESS

		self.assertEqual(dict(HOME_BY_ACCESS)[CAN_SETUP], "anant-settings")
		sidebar = frappe.get_doc("Sidebar", "Anant") if frappe.db.exists("Sidebar", "Anant") else None
		if sidebar:
			self.assertNotIn("anant-setup", [i.get("link_to") for i in sidebar.get("items", [])])

	def test_save_companies_switches_uses_anant(self):
		company = frappe.get_all("Company", pluck="name", limit=1)
		if not company:
			self.skipTest("no company on this site")
		setup.save_companies([company[0]])
		self.assertEqual(frappe.db.get_value("Anant Company Settings", company[0], "enabled"), 1)
		setup.save_companies([])
		self.assertEqual(frappe.db.get_value("Anant Company Settings", company[0], "enabled"), 0)
