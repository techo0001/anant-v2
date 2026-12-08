# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AnantWorkflowMap(Document):
	def autoname(self):
		self._keep_all_companies()
		self.name = f"{self.workflow} - {self.company or _('All companies')}"

	def _keep_all_companies(self):
		# Frappe fills an empty Company link from the user's default company; a map saved for
		# "all companies" must stay empty.
		if self.flags.get("all_companies"):
			self.company = None

	def validate(self):
		self._keep_all_companies()
		from anant.services.workflows import check_map

		problems = check_map(self)
		self.problems = "\n".join(problems)
		if self.status == "Active" and problems:
			frappe.throw(
				_("This map has problems, so it cannot be active:<br>{0}").format("<br>".join(problems))
			)

	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)
