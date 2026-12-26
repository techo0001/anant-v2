# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AnantQualityPlan(Document):
	def validate(self):
		if self.project and not self.company:
			self.company = frappe.db.get_value("Project", self.project, "company")
		if self.project and not self.project_type:
			self.project_type = frappe.db.get_value("Project", self.project, "project_type")
		if not self.is_new():
			prev_status = frappe.db.get_value("Anant Quality Plan", self.name, "status")
			if prev_status in ("Approved", "Superseded") and not getattr(self.flags, "anant_qap_system", False):
				frappe.throw(
					_(
						"An approved or superseded Quality Plan cannot be edited directly. "
						"Create a new revision instead."
					)
				)
