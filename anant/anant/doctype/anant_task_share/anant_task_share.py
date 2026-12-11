# Copyright (c) 2026, Techo ERP and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class AnantTaskShare(Document):
	"""Why Anant shared a task with someone who is not on its team (a review, an inspection, an
	invitation). The share is taken back once no reason is left (see services/team.release)."""
