// The Limits table offers only the limits and If Not Met actions of the rule's feature.
frappe.ui.form.on("Anant Rule", {
	setup(frm) {
		frm._catalogue = null;
	},
	async refresh(frm) {
		if (!frm._catalogue) {
			const r = await frappe.xcall("anant.anant.doctype.anant_rule.anant_rule.get_catalogue");
			frm._catalogue = r || {};
		}
		apply_feature(frm);
	},
	feature(frm) {
		apply_feature(frm);
	},
});

frappe.ui.form.on("Anant Rule Limit", {
	limit(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const info = ((frm._catalogue || {})[frm.doc.feature] || { limits: [] }).limits.find((l) => l.limit === row.limit);
		if (info && info.kind === "switch") frappe.model.set_value(cdt, cdn, "value", null);
	},
});

function apply_feature(frm) {
	const cat = (frm._catalogue || {})[frm.doc.feature];
	const grid = frm.fields_dict.limits.grid;
	const limits = cat ? cat.limits.map((l) => l.limit) : [];
	const actions = cat ? cat.actions : ["Block"];
	grid.update_docfield_property("limit", "options", [""].concat(limits).join("\n"));
	grid.update_docfield_property("if_not_met", "options", actions.join("\n"));
	frm.set_df_property("limits", "description", cat
		? __("Numeric limits need a value. Yes/No limits (for example Evidence required) need no value.")
		: __("Select the feature first."));
	frm.toggle_display("limits", !!cat);
	frm.refresh_field("limits");
}
