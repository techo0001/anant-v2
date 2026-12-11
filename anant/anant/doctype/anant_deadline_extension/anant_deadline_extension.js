// Approvers decide on Approvals (see anant.ui.request_buttons).
frappe.ui.form.on("Anant Deadline Extension", {
	refresh(frm) {
		if (!window.anant || !anant.ui.request_buttons) return;
		anant.ui.request_buttons(frm, false);
	},
});
