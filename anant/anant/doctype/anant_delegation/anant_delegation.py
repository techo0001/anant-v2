import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, date_diff, getdate

DEFAULT_MAX_DAYS = 30


class AnantDelegation(Document):
	def validate(self):
		from anant.constants import CAN_SETUP
		from anant.services.access import clear_delegation_cache, has_access

		me = frappe.session.user
		# the person named answers (accepts or declines) on their own record
		answering = self.flags.anant_answer and me == self.to_user
		if not answering and self.from_user != me and me != "Administrator" and not has_access(CAN_SETUP, me, own_only=True):
			frappe.throw(_("You can only hand your own work to someone while you are away."), frappe.PermissionError)
		if self.from_user == self.to_user:
			frappe.throw(_("Pick someone other than the person who is away."))
		if getdate(self.to_date) < getdate(self.from_date):
			frappe.throw(_("The end date is before the start date."))
		if self.active:
			self.check_delegate_and_period()
			if not answering and self.rule_relevant_change():
				from anant.services import rules

				rules.check_out_of_office(self)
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

	def rule_relevant_change(self) -> bool:
		"""A new out of office, or one whose dates, stand-in or reason changed, is checked against
		the Anant Rule for Out of Office."""
		if self.is_new():
			return True
		before = self.get_doc_before_save()
		return not before or any(
			str(before.get(f) or "") != str(self.get(f) or "") for f in ("from_date", "to_date", "to_user", "company", "reason")
		)

	def check_delegate_and_period(self):
		"""Audit F-02: only someone with permissions worth handing on can name a stand-in; the stand-in is
		an enabled desk user who can see the company; and the period has a limit (Anant Settings)."""
		from anant.constants import CAN_WORK
		from anant.services.access import NOT_DELEGATED, access_list, user_can_access_company
		from anant.services.levels import approves_at_a_level

		handed_on = set(access_list(self.from_user, own_only=True)) - NOT_DELEGATED - {CAN_WORK}
		if not handed_on and not approves_at_a_level(self.from_user):
			frappe.throw(
				_("{0} has no reviewing, approving, deciding or inspection work to hand on while away.").format(self.from_user),
				frappe.PermissionError,
			)
		to = frappe.db.get_value("User", self.to_user, ["enabled", "user_type"], as_dict=True)
		if not to or not to.enabled or to.user_type != "System User":
			frappe.throw(_("{0} cannot act for anyone: pick an active desk user.").format(self.to_user), frappe.PermissionError)
		if self.company and not user_can_access_company(self.to_user, self.company):
			frappe.throw(_("{0} cannot see {1}, so they cannot act for anyone there.").format(self.to_user, self.company), frappe.PermissionError)
		longest = cint(frappe.db.get_single_value("Anant Settings", "max_delegation_days")) or DEFAULT_MAX_DAYS
		days = date_diff(self.to_date, self.from_date) + 1
		if days > longest:
			frappe.throw(
				_("Someone can act for you for at most {0} days at a time ({1} days asked). Set up a new period when this one ends.").format(
					longest, days
				)
			)

	def on_update(self):
		# the person acting holds the roles of the person away while it is accepted and in its dates
		from anant.services import delegation_roles

		delegation_roles.sync(self)

	def on_trash(self):
		from anant.services import delegation_roles
		from anant.services.access import clear_delegation_cache

		delegation_roles.release(self)
		clear_delegation_cache()
