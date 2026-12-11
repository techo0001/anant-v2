// Settings: the Anant sidebar's way into Anant Settings (with each company's settings on its
// Companies tab). A page, not a plain link to the form, so only people who set Anant up see it in
// the sidebar: its roles follow the "Manage Anant setup" duty.
const anant_open_settings = () => frappe.set_route("Form", "Anant Settings");
frappe.pages["anant-settings"].on_page_load = anant_open_settings;
frappe.pages["anant-settings"].on_page_show = anant_open_settings;
