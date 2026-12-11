# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AnantInspectionTemplate(Document):
	def validate(self):
		for item in self.items:
			if item.answer_type == "Safe or not safe" and self.check_type != "Safety":
				frappe.throw(
					_("Row {0}: 'Safe or not safe' answers belong in safety templates.").format(item.idx)
				)
			if item.min_value is not None and item.max_value and item.min_value > item.max_value:
				frappe.throw(_("Row {0}: Min is above Max.").format(item.idx))
