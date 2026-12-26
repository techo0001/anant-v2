frappe.ui.form.on("Anant Quality Plan", {
	refresh(frm) {
		frm.add_custom_button(
			__("Download QAP CSV Template"),
			() => {
				frappe.call({
					method: "anant.api.qap.download_sample_csv",
					type: "GET",
					callback(r) {
						if (!r.message) return;
						const blob = new Blob([r.message.content], { type: "text/csv;charset=utf-8;" });
						const url = URL.createObjectURL(blob);
						const a = document.createElement("a");
						a.href = url;
						a.download = r.message.filename || "anant_qap_template.csv";
						a.click();
						URL.revokeObjectURL(url);
					},
				});
			},
			__("Actions")
		);

		if (frm.is_new()) return;
		// a plan under approval, approved or superseded is changed only through its buttons
		if (!["Draft", "Revision Requested"].includes(frm.doc.status)) frm.disable_form();

		if (["Draft", "Revision Requested"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Import Points (Excel / CSV)"), async () => {
				if (frm.is_dirty()) await frm.save();
				if (!frm.doc.import_sheet && !frm.doc.qap_document) {
					frappe.msgprint(__("Attach an Excel (.xlsx) or CSV QAP file in QAP Checklist File first."));
					return;
				}
				frappe.call({
					method: "anant.api.qap.import_points",
					args: { plan: frm.doc.name, replace: 1 },
					freeze: true,
					freeze_message: __("Importing QAP inspection points..."),
					callback(r) {
						if (!r.message) return;
						const msg = __("Imported {0} inspection point(s).", [r.message.imported]);
						frappe.show_alert({ message: msg, indicator: "green" });
						if ((r.message.warnings || []).length) {
							frappe.msgprint({
								title: __("Import Notices"),
								message: r.message.warnings.map(frappe.utils.escape_html).join("<br>"),
								indicator: "orange",
							});
						}
						frm.reload_doc();
					},
				});
			});

			frm.add_custom_button(__("Submit for Approval"), async () => {
				if (frm.is_dirty()) await frm.save();
				frappe.call({
					method: "anant.api.qap.submit_plan",
					args: { plan: frm.doc.name },
					freeze: true,
					callback() {
						frappe.show_alert({ message: __("QAP submitted for approval."), indicator: "blue" });
						frm.reload_doc();
					},
				});
			}).addClass("btn-primary");
		}

		if (frm.doc.status === "Submitted for Approval") {
			frm.add_custom_button(__("Approve QAP"), () => {
				frappe.prompt(
					[{ fieldname: "remarks", fieldtype: "Small Text", label: __("Approval Remarks") }],
					(values) => {
						frappe.call({
							method: "anant.api.qap.approve_plan",
							args: { plan: frm.doc.name, remarks: values.remarks || "" },
							freeze: true,
							freeze_message: __("Approving QAP and generating templates..."),
							callback(r) {
								const tpls = (r.message && r.message.templates) || [];
								const note = tpls.length
									? __("QAP approved and converted to {0} template(s).", [tpls.length])
									: __("QAP approved.");
								frappe.show_alert({ message: note, indicator: "green" });
								frm.reload_doc();
							},
						});
					},
					__("Approve Quality Plan"),
					__("Approve")
				);
			}).addClass("btn-primary");

			frm.add_custom_button(__("Return for Amendment"), () => {
				frappe.prompt(
					[{ fieldname: "remarks", fieldtype: "Small Text", label: __("Amendments Required"), reqd: 1 }],
					(values) => {
						frappe.call({
							method: "anant.api.qap.request_revision",
							args: { plan: frm.doc.name, remarks: values.remarks },
							freeze: true,
							callback() {
								frappe.show_alert({ message: __("Returned for amendment."), indicator: "orange" });
								frm.reload_doc();
							},
						});
					},
					__("Return for Amendment"),
					__("Return")
				);
			});
		}

		if (frm.doc.status === "Approved") {
			frm.add_custom_button(__("Update Inspection Templates"), () => {
				frappe.call({
					method: "anant.api.qap.convert_to_templates",
					args: {
						plan: frm.doc.name,
						plan_open_tasks: frm.doc.auto_plan_open_tasks ? 1 : 0,
					},
					freeze: true,
					freeze_message: __("Building Quality Inspection Template(s)..."),
					callback(r) {
						const tpls = (r.message && r.message.templates) || [];
						frappe.show_alert({
							message: __("{0} Quality Inspection Template(s) updated.", [tpls.length]),
							indicator: "green",
						});
						frm.reload_doc();
					},
				});
			}).addClass("btn-primary");
		}

		if (["Approved", "Superseded"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Create New Revision"),
				() => {
					frappe.call({
						method: "anant.api.qap.create_revision",
						args: { plan: frm.doc.name },
						freeze: true,
						callback(r) {
							if (r.message && r.message.name) {
								frappe.set_route("Form", "Anant Quality Plan", r.message.name);
							}
						},
					});
				},
				__("Actions")
			);
		}
	},
});
