import frappe
from frappe import _
from frappe.model.document import Document

from anant.services import rules


class AnantRule(Document):
	def validate(self):
		if self.feature not in rules.FEATURES:
			frappe.throw(_("Select the feature this rule applies to."))
		allowed = rules.ACTIONS[self.feature]
		seen = set()
		for row in self.limits:
			kind, features = rules.LIMITS.get(row.limit, (None, ()))
			if self.feature not in features:
				frappe.throw(_("Row {0}: {1} does not apply to {2}.").format(row.idx, _(row.limit), _(self.feature)))
			if row.limit in seen:
				frappe.throw(_("Row {0}: {1} is listed more than once.").format(row.idx, _(row.limit)))
			seen.add(row.limit)
			if kind == rules.NUMBER and (row.value or 0) <= 0:
				frappe.throw(_("Row {0}: enter a value above 0 for {1}.").format(row.idx, _(row.limit)))
			if kind == rules.SWITCH:
				row.value = None
			row.if_not_met = row.if_not_met or rules.BLOCK
			if row.if_not_met not in allowed:
				frappe.throw(
					_("Row {0}: {1} is not available for {2}. Use {3}.").format(
						row.idx, _(row.if_not_met), _(self.feature), " / ".join(_(a) for a in allowed)
					)
				)
		refers = any(r.if_not_met == rules.REFER for r in self.limits)
		if refers and not self.higher_approver_role:
			frappe.throw(_("Higher Approver Role is required because a limit refers requests to a higher approver."))
		if not refers:
			self.higher_approver_role = None
		if self.feature == rules.OUT_OF_OFFICE:
			self.project = self.task_priority = None
		if self.feature != rules.INSPECTION:
			self.inspection_type = None
		if self.condition:
			try:
				compile(self.condition.strip(), "<condition>", "eval")
			except SyntaxError as e:
				frappe.throw(_("The condition is not a valid expression: {0}").format(e.msg))


@frappe.whitelist()
def get_catalogue():
	frappe.has_permission("Anant Rule", "read", throw=True)
	return rules.catalogue()
