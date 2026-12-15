"""Remove the sidebar Frappe made from the Anant v1 menu when the site moved to version 16.

That move turned v1's Anant workspace into a site sidebar of its own ("Anant (Custom)", merged
from "Anant", in a custom module of the same name). Its links are v1's (Task Exit Request, Task
Exit Event, the handover inbox), and the desktop's Anant icon opened its first one, a doctype that
no longer exists. Anant ships its own sidebar, so the old one goes.

Only a sidebar that is not shipped by an app, was merged from the "Anant" workspace, and holds no
link that still works outside Anant is removed. A sidebar with any other live link is left alone
and listed in the Error Log. The custom module goes too, when nothing else uses it."""

import json

import frappe

LINK_TYPES = ("DocType", "Page", "Report", "Workspace", "Dashboard")


def execute():
	if not frappe.db.exists("DocType", "Sidebar") or not frappe.db.has_column("Sidebar", "merged_from"):
		return
	modules = set()
	for sb in frappe.get_all("Sidebar", filters={"standard": 0}, fields=["name", "module", "merged_from"]):
		if sb.name == "Anant" or "Anant" not in merged_from(sb.merged_from):
			continue
		live = live_links(sb.name)
		if live:
			frappe.log_error(
				title="Anant kept an old sidebar",
				message=f"Sidebar {sb.name} was made from the Anant v1 menu but still links to {', '.join(live)}, so it was kept.",
			)
			continue
		frappe.delete_doc("Sidebar", sb.name, force=True, ignore_permissions=True, ignore_missing=True)
		if sb.module and sb.module != "Anant":
			modules.add(sb.module)
	for module in modules:
		remove_module_if_unused(module)
	frappe.clear_cache()


def merged_from(value) -> list:
	try:
		names = json.loads(value or "[]")
	except ValueError:
		return []
	return names if isinstance(names, list) else []


def live_links(sidebar: str) -> list[str]:
	"""Links in the sidebar that still open something outside Anant."""
	own = set(
		frappe.get_all("Sidebar Item", filters={"parenttype": "Sidebar", "parent": "Anant"}, pluck="link_to")
	)
	out = []
	for item in frappe.get_all(
		"Sidebar Item",
		filters={"parenttype": "Sidebar", "parent": sidebar},
		fields=["link_type", "link_to"],
	):
		if item.link_type not in LINK_TYPES or not item.link_to or item.link_to in own:
			continue
		if not frappe.db.exists(item.link_type, item.link_to):
			continue  # v1's doctypes and pages are gone
		if frappe.db.get_value(item.link_type, item.link_to, "module") == "Anant":
			continue  # Anant's own sidebar and pages cover it
		out.append(f"{item.link_type} {item.link_to}")
	return out


def remove_module_if_unused(module: str):
	if not frappe.db.get_value("Module Def", module, "custom"):
		return
	for parent, fieldname in frappe.get_all(
		"DocField",
		filters={"fieldtype": "Link", "options": "Module Def", "parenttype": "DocType"},
		fields=["parent", "fieldname"],
		as_list=True,
	):
		if parent == "Module Def" or not frappe.db.table_exists(parent):
			continue
		if frappe.db.exists(parent, {fieldname: module}):
			return
	frappe.delete_doc("Module Def", module, force=True, ignore_permissions=True, ignore_missing=True)
