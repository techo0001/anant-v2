# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

# set only by the plan's own actions (services/qap.py); "read only" alone would not stop an API call
CONTROLLED = (
	"status",
	"revision_no",
	"supersedes",
	"submitted_by",
	"submitted_on",
	"approved_by",
	"approved_on",
	"reviewer_remarks",
)
EDITABLE = ("Draft", "Revision Requested")


class AnantQualityPlan(Document):
	def validate(self):
		if self.project and not self.company:
			self.company = frappe.db.get_value("Project", self.project, "company")
		if self.project and not self.project_type:
			self.project_type = frappe.db.get_value("Project", self.project, "project_type")
		if not self.flags.anant_qap_system:
			self.check_direct_edit()

	def check_direct_edit(self):
		before = None if self.is_new() else self.get_doc_before_save()
		if before is None:
			self.status, self.revision_no = "Draft", 0
			for field in CONTROLLED[2:]:
				self.set(field, None)
			self.set("generated_templates", [])
			return
		if before.status == "Submitted for Approval":
			frappe.throw(_("This Quality Plan is pending approval and cannot be edited. Return it for amendment first."))
		if before.status not in EDITABLE:
			frappe.throw(
				_("An approved or superseded Quality Plan cannot be edited. Create a new revision instead.")
			)
		for field in CONTROLLED:
			self.set(field, before.get(field))

	def on_trash(self):
		if self.status in ("Approved", "Superseded"):
			frappe.throw(_("An approved or superseded Quality Plan cannot be deleted."))
