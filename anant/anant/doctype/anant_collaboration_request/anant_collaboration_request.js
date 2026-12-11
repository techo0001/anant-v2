// The invitee answers on My Work; a manager decides on Approvals (see anant.ui.request_buttons).
frappe.ui.form.on("Anant Collaboration Request", {
	refresh(frm) {
		if (!window.anant || !anant.ui.request_buttons) return;
		anant.ui.request_buttons(frm, frm.doc.status === "Waiting for answer" && frm.doc.ask_user === frappe.session.user);
	},
});
