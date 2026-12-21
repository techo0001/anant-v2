# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class AnantSettings(Document):
	def on_update(self):
		from anant.services.connected_apps import on_settings_update

		on_settings_update(self)
