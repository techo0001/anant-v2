import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class AnantDelegation(Document):
	def validate(self):
		from anant.constants import DUTY_SETUP
		from anant.services.duties import clear_delegation_cache, has_duty

		me = frappe.session.user
		if self.from_user != me and me != "Administrator" and not has_duty(DUTY_SETUP, me, own_only=True):
			frappe.throw(_("You can only hand your own work to someone while you are away."), frappe.PermissionError)
		if self.from_user == self.to_user:
			frappe.throw(_("Pick someone other than the person who is away."))
		if getdate(self.to_date) < getdate(self.from_date):
			frappe.throw(_("The end date is before the start date."))
		if self.active:
			overlap = frappe.get_all(
				"Anant Delegation",
				filters={
					"from_user": self.from_user,
					"active": 1,
					"name": ["!=", self.name or ""],
					"from_date": ["<=", self.to_date],
					"to_date": [">=", self.from_date],
				},
				fields=["name", "company", "to_user"],
			)
			for row in overlap:
				if not row.company or not self.company or row.company == self.company:
					frappe.throw(
						_("{0} already has someone acting for them in these dates ({1}).").format(
							self.from_user, row.name
						)
					)
		clear_delegation_cache()

	def on_trash(self):
		from anant.services.duties import clear_delegation_cache

		clear_delegation_cache()
