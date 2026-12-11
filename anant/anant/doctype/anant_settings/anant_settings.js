// Anant Settings: the Companies tab lists each company's own Anant settings (Anant Company
// Settings), so everything Anant is set up with is reached from one place.
frappe.ui.form.on("Anant Settings", {
	refresh(frm) {
		anant_company_settings(frm);
	},
});

const anant_company_settings = (frm) => {
	const field = frm.get_field("company_settings_html");
	if (!field) return;
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const yes = (v) => (Number(v) ? __("Yes") : __("No"));
	Promise.all([
		frappe.db.get_list("Company", { fields: ["name"], limit: 500, order_by: "name asc" }),
		frappe.db.get_list("Anant Company Settings", {
			fields: ["name", "company", "enabled", "handover_needs_approval", "review_sla_hours", "approval_sla_hours",
				"check_sla_hours", "hide_inspector_from_team", "enable_morning_digest", "block_start_on_dependencies"],
			limit: 500,
		}),
	]).then(([companies, rows]) => {
		const by_company = Object.fromEntries(rows.map((r) => [r.company, r]));
		const body = companies.map((c) => {
			const s = by_company[c.name];
			const url = `/app/anant-company-settings/${encodeURIComponent(c.name)}`;
			return s
				? `<tr><td><a href="${url}">${esc(c.name)}</a></td><td>${yes(s.enabled)}</td><td>${yes(s.handover_needs_approval)}</td>
					<td>${esc(s.review_sla_hours || 24)} / ${esc(s.approval_sla_hours || 24)} / ${esc(s.check_sla_hours || 48)}</td>
					<td>${yes(s.hide_inspector_from_team)}</td><td>${yes(s.enable_morning_digest)}</td><td>${yes(s.block_start_on_dependencies)}</td>
					<td><a class="btn btn-xs btn-default" href="${url}">${__("Open")}</a></td></tr>`
				: `<tr class="text-muted"><td>${esc(c.name)}</td><td colspan="6">${__("Not set up for Anant yet")}</td>
					<td><button class="btn btn-xs btn-default" data-new-company="${esc(c.name)}">${__("Set up")}</button></td></tr>`;
		}).join("");
		field.$wrapper.html(companies.length
			? `<p class="text-muted">${__("Each company's own settings. Open one to change it.")}</p>
				<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr><th>${__("Company")}</th><th>${__("Uses Anant")}</th><th>${__("Leaving needs approval")}</th>
				<th>${__("Service levels (hours): reviews / approvals / inspections")}</th><th>${__("Blind audit")}</th>
				<th>${__("Morning summary")}</th><th>${__("Dependencies block start")}</th><th></th></tr></thead>
				<tbody>${body}</tbody></table></div>`
			: `<p class="text-muted">${__("Create a company in ERPNext first.")}</p>`);
		field.$wrapper.find("[data-new-company]").on("click", function () {
			frappe.new_doc("Anant Company Settings", { company: $(this).data("new-company"), enabled: 1 });
		});
	});
};
