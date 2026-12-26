frappe.ui.form.on("Anant Quality Inspection", {
	refresh(frm) {
		if (frm.is_new() || !["Open", "Postponed"].includes(frm.doc.status)) return;
		const pending = (frm.doc.witnesses || []).filter((w) => w.status === "Pending");
		if (!pending.length) return;

		frm.add_custom_button(__("Record Witness Sign-Off"), () => {
			const party_options = [...new Set(pending.map((w) => w.party_type))];
			frappe.prompt(
				[
					{
						fieldname: "party_type",
						fieldtype: "Select",
						label: __("Verifying Party"),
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
						fieldname: "representative_name",
						fieldtype: "Data",
						label: __("Representative Name"),
					},
					{
						fieldname: "remarks",
						fieldtype: "Small Text",
						label: __("Remarks"),
						mandatory_depends_on: "eval:doc.decision === 'Rejected'",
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
							representative_name: values.representative_name || "",
						},
						freeze: true,
						callback() {
							frappe.show_alert({
								message: __("Sign-off recorded."),
								indicator: values.decision === "Approved" ? "green" : "red",
							});
							frm.reload_doc();
						},
					});
				},
				__("Witness Sign-Off"),
				__("Submit")
			);
		});
	},
});
