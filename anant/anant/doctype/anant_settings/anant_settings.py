# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AnantSettings(Document):
	def validate(self):
		from anant.services.duties import role_may_hold_duties

		seen = set()
		for row in self.duties:
			if not role_may_hold_duties(row.role):
				frappe.throw(
					_("Row {0}: {1} cannot hold an Anant duty. Pick a role given to particular people who use the desk.").format(
						row.idx, row.role
					),
					frappe.PermissionError,
				)
			key = (row.duty, row.role)
			if key in seen:
				frappe.throw(_("Row {0}: {1} already holds '{2}'.").format(row.idx, row.role, row.duty))
			seen.add(key)

	def on_update(self):
		from anant.install import sync_page_roles
		from anant.services.duties import clear_cache

		clear_cache()
		before = self.get_doc_before_save()
		old = {(d.duty, d.role) for d in before.duties} if before else set()
		new = {(d.duty, d.role) for d in self.duties}
		if old != new:
			from anant.install import setup_project_access

			sync_page_roles()
			setup_project_access()
