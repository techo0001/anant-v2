"""The site's Quality menu: named "Quality and Safety", with Anant's Quality Plans in it.

ERPNext ships the Quality sidebar and a site cannot edit it, so everything here is saved the way the
desk's own editor saves it: as the site's arrangement (Custom Sidebar, and the site's Dock). ERPNext's
records are not touched and an ERPNext update cannot undo it.

Runs once for a site, on install or by a patch, never on migrate: what people move, rename or bring
back afterwards stays as they left it.

The Safety records in RETIRED were made on the site itself, as copies of ERPNext's quality ones. They
only leave the menu: the DocTypes and every record in them are kept and still open from search."""

import frappe

QUALITY_MODULE = "Quality Management"
TITLE = "Quality and Safety"
PLAN = "Anant Quality Plan"
# "Safety plan" is what the site calls Safety Goal; the template is of no use without the feedback
RETIRED = ("Safety Goal", "Safety Procedure", "Safety Feedback", "Safety Feedback Template")


def arrange():
	"""Name the menu, add Quality Plans and take the retired safety records out. A menu that cannot be
	saved is logged; it never stops an install or a migrate."""
	if not frappe.db.exists("DocType", "Custom Sidebar") or not frappe.db.exists(
		"Sidebar", {"module": QUALITY_MODULE}
	):
		return
	frappe.db.savepoint("anant_quality_menu")
	try:
		sidebar = _arrange_sidebar()
		_clean_personal_menus(sidebar)
		_name_dock_entry(sidebar)
	except Exception:
		frappe.db.rollback(save_point="anant_quality_menu")
		frappe.log_error(title="Anant: could not arrange the Quality and Safety menu")
		return
	frappe.clear_cache()


def _arrange_sidebar() -> str:
	from frappe.desk.doctype.custom_sidebar.address import SidebarAddress
	from frappe.desk.doctype.custom_sidebar.custom_sidebar import arrangement_of, write_layer

	address = SidebarAddress.of(module=QUALITY_MODULE)
	items = place_plan(without_retired(arrangement_of(address, None)))
	layer = address.layer(None)
	# a name the site already chose for this menu stays
	write_layer(address, None, items, label=(layer and layer.label) or TITLE)
	return address.sidebar


def _linked(row) -> str | None:
	return row.get("link_to") if row.get("link_type") == "DocType" and row.get("type") == "Link" else None


def without_retired(items: list[dict]) -> list[dict]:
	"""Rows the site added are dropped; one that comes with an app can only be hidden."""
	out = []
	for row in items:
		if _linked(row) in RETIRED:
			if row.get("added"):
				continue
			row = {**row, "hidden": 1}
		out.append(row)
	return out


def place_plan(items: list[dict]) -> list[dict]:
	"""Quality Plans right after Quality Inspection, in the same section; without one, first in the
	menu's Quality section, or else at the end."""
	if any(_linked(row) == PLAN for row in items):
		return items
	at, child = len(items), 0
	for i, row in enumerate(items):
		if _linked(row) == "Quality Inspection":
			at, child = i + 1, row.get("child") or 0
			break
		if row.get("type") == "Section Break" and (row.get("label") or "").strip().lower() == "quality":
			at, child = i + 1, 1
	plan = {
		"type": "Link",
		"link_type": "DocType",
		"link_to": PLAN,
		"label": "Quality Plan",
		"icon": "file-check",
		"child": child,
		"added": 1,
	}
	return [*items[:at], plan, *items[at:]]


def _clean_personal_menus(sidebar: str):
	"""People who arranged this menu for themselves may hold the retired records in their own copy."""
	names = frappe.get_all(
		"Sidebar Item",
		filters={"parenttype": "Custom Sidebar", "link_type": "DocType", "link_to": ["in", RETIRED]},
		pluck="parent",
		distinct=True,
	)
	for name in names:
		doc = frappe.get_doc("Custom Sidebar", name)
		if not doc.user or (doc.sidebar or sidebar) != sidebar or doc.module != QUALITY_MODULE:
			continue
		doc.set("sidebar_items", [row for row in doc.sidebar_items if row.link_to not in RETIRED])
		doc.save(ignore_permissions=True)


def _name_dock_entry(sidebar: str):
	"""The same name on the dock, the strip of modules beside the menu."""
	from frappe.desk.doctype.dock import dock

	app = frappe.db.get_value("Sidebar", sidebar, "app") or "erpnext"
	base = {dock.dock_key(entry): entry for entry in dock.get_app_base(app)}
	rows = dock.resolve_app_dock(app, upto="site", gated=False)
	entry = next((r for r in rows if r["link_type"] == "Sidebar" and r["link_to"] == sidebar), None)
	if not entry or entry.get("title") != (base.get(dock.dock_key(entry)) or {}).get("title"):
		return  # not on the dock, or already renamed by the site
	entry["title"] = TITLE
	dock.save_site_dock(app, rows)
