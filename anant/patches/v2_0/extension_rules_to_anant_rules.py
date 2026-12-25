"""Deadline extension rules move into Anant Rule (one doctype for the rules of every feature, with
a Limits table). Each Anant Deadline Extension Rule becomes an Anant Rule for Deadline Extension
with the same name, scope and limits, so requests are checked exactly as before; then the old
doctype is removed. Requests keep pointing at their rule by name."""

import frappe

OLD = "Anant Deadline Extension Rule"
REFER = "Refer to higher approver"


def execute():
	if not frappe.db.table_exists(OLD) or not frappe.db.table_exists("Anant Rule"):
		return
	frappe.reload_doc("anant", "doctype", "anant_rule_limit")
	frappe.reload_doc("anant", "doctype", "anant_rule")
	for old in frappe.get_all(OLD, fields=["*"]):
		if frappe.db.exists("Anant Rule", old.name):
			continue
		escalate = old.if_not_met == "Send to a higher approver" and bool(old.higher_approver_role)
		over = REFER if escalate else "Block"
		limits = []
		for field, limit in (
			("max_days", "Maximum days per request"),
			("max_extensions", "Maximum extensions per task"),
			("min_days_before_due", "Minimum notice before due date (days)"),
		):
			if (old.get(field) or 0) > 0:
				limits.append({"limit": limit, "value": old.get(field), "if_not_met": over})
		if old.evidence_required:
			limits.append({"limit": "Evidence required", "if_not_met": "Block"})
		if old.who_can_ask == "Task Owner only":
			limits.append({"limit": "Restricted to the Task Owner", "if_not_met": "Block"})
		rule = frappe.get_doc(
			{
				"doctype": "Anant Rule",
				"rule_name": old.rule_name or old.name,
				"feature": "Deadline Extension",
				"enabled": old.enabled,
				"sort_order": old.sort_order,
				"company": old.company,
				"project": old.project,
				"task_priority": old.task_priority,
				"condition": old.condition,
				"higher_approver_role": old.higher_approver_role if escalate else None,
				"limits": limits,
			}
		)
		rule.flags.ignore_links = True
		rule.insert(ignore_permissions=True, set_name=old.name)
	frappe.delete_doc("DocType", OLD, force=True, ignore_missing=True, ignore_on_trash=True)
