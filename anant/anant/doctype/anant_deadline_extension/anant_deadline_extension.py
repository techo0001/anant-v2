# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

from frappe.model.document import Document
from frappe.utils import date_diff


class AnantDeadlineExtension(Document):
	def validate(self):
		if self.current_end_date and self.new_end_date:
			self.extra_days = date_diff(self.new_end_date, self.current_end_date)
