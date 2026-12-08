// Quality Actions raised from an Anant check link back to the task and the check.
frappe.ui.form.on("Quality Action", {
	refresh(frm) {
		if (!frm.doc.anant_task) return;
		frm.add_custom_button(__("Open task"), () => frappe.set_route("Form", "Task", frm.doc.anant_task));
		if (frm.doc.anant_check_doctype && frm.doc.anant_check) {
			frm.add_custom_button(__("Open check"), () =>
				frappe.set_route("Form", frm.doc.anant_check_doctype, frm.doc.anant_check)
			);
		}
	},
});
