frappe.ui.form.on("Anant Quality Inspection", {
	refresh(frm) {
		if (frm.is_new() || !["Open", "Postponed"].includes(frm.doc.status)) return;
		const pending = (frm.doc.witnesses || []).filter((w) => w.status === "Pending");
		if (!pending.length) return;

		frm.add_custom_button(__("Record Witness Sign-off"), () => {
			const party_options = [...new Set(pending.map((w) => w.party_type))];
			frappe.prompt(
				[
					{
						fieldname: "party_type",
						fieldtype: "Select",
						label: __("Verifying party"),
						options: party_options.join("\n"),
						default: party_options[0],
						reqd: 1,
					},
					{
						fieldname: "decision",
						fieldtype: "Select",
						label: __("Decision"),
						options: "Approved\nRejected",
						default: "Approved",
						reqd: 1,
					},
					{
						fieldname: "remarks",
						fieldtype: "Small Text",
						label: __("Witness remarks"),
					},
				],
				(values) => {
					frappe.call({
						method: "anant.api.qap.witness_sign_off",
						args: {
							inspection: frm.doc.name,
							party_type: values.party_type,
							decision: values.decision,
							remarks: values.remarks || "",
						},
						freeze: true,
						callback() {
							frappe.show_alert({
								message: __("Witness sign-off recorded."),
								indicator: values.decision === "Approved" ? "green" : "red",
							});
							frm.reload_doc();
						},
					});
				},
				__("Multi-Party Witness Sign-off"),
				__("Submit Sign-off")
			);
		});
	},
});
