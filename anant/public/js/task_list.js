// Show the Anant stage on the standard Task list.
frappe.listview_settings["Task"] = frappe.listview_settings["Task"] || {};
(() => {
	const settings = frappe.listview_settings["Task"];
	const fields = settings.add_fields || [];
	if (!fields.includes("anant_stage")) fields.push("anant_stage");
	settings.add_fields = fields;
})();
