import frappe
from frappe import _
from frappe.model.document import Document


class AnantDeadlineExtensionRule(Document):
	def validate(self):
		for field in ("max_days", "max_extensions", "min_days_before_due"):
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} cannot be below 0.").format(_(self.meta.get_label(field))))
		if self.condition:
			try:
				compile(self.condition.strip(), "<condition>", "eval")
			except SyntaxError as e:
				frappe.throw(_("The condition is not a valid expression: {0}").format(e.msg))
		if self.if_not_met != "Send to a higher approver":
			self.higher_approver_role = None
