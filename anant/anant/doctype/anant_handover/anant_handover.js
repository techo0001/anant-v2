// The new owner answers on My Work; a manager decides on Approvals (see anant.ui.request_buttons).
frappe.ui.form.on("Anant Handover", {
	refresh(frm) {
		if (!window.anant || !anant.ui.request_buttons) return;
		anant.ui.request_buttons(frm, frm.doc.status === "Waiting for new owner" && frm.doc.to_user === frappe.session.user);
	},
});
