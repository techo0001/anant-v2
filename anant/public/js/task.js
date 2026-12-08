// Anant on ERPNext's own Task form: stage track, Task menu, next step button, reviews and checks tab.
// No form override: this only adds to the standard form.

frappe.ui.form.on("Task", {
	refresh(frm) {
		if (frm.is_new() || !window.anant) return;
		anant.task_form.load(frm);
	},
});

frappe.provide("anant.task_form");

anant.task_form.load = (frm) => {
	anant
		.get("task.panel", { task: frm.doc.name })
		.then((p) => {
			frm.__anant = p;
			anant.task_form.track(frm, p);
			anant.task_form.menu(frm, p);
			anant.task_form.panel(frm, p);
		})
		.catch(() => {});
};

anant.task_form.reload = (frm) => frm.reload_doc();

anant.task_form.track = (frm, p) => {
	const stopped = p.stopped_by
		? `<div class="anant-banner is-red" role="alert">${__(
				"Work is stopped by safety check {0}. A safety re-check has to pass before the task can move.",
				[`<a href="/app/anant-safety-check/${p.stopped_by}">${p.stopped_by}</a>`]
		  )}</div>`
		: "";
	const html = `<div class="anant-form-panel">${stopped}
		<div class="anant-form-bar"><div>${anant.ui.pill(p.stage)}
		${p.workflow_state ? `<span class="text-muted small"> ${anant.esc(p.workflow_state)}</span>` : ""}</div></div>
		${anant.ui.track(p.stage)}</div>`;
	frm.dashboard.clear_headline && frm.dashboard.clear_headline();
	if (frm.__anant_section) frm.__anant_section.remove();
	frm.__anant_section = $(html).prependTo(frm.layout.wrapper);
};

anant.task_form.menu = (frm, p) => {
	const group = __("Task");
	const task = frm.doc.name;
	const done = () => anant.task_form.reload(frm);
	const me = p.team.find((m) => m.user === frappe.session.user);
	const open = !["Done", "Cancelled"].includes(p.stage);

	const f = p.features;
	if (p.is_member && open && !f.enable_collaboration && !f.enable_extensions && !f.enable_handover) {
		frm.dashboard.set_headline(
			__("Ask for help, Ask for more time, Hand over and Leave this task are switched off. An Anant administrator can turn them on in Anant Setup > Features or with the Setup Wizard."),
			"yellow"
		);
	}
	if (p.is_member && open) {
		if (p.features.enable_collaboration)
			frm.add_custom_button(__("Ask for help"), () => anant.dialogs.ask_for_help(task, me && me.share).then(done), group);
		if (p.features.enable_extensions && !p.open_requests.extension)
			frm.add_custom_button(__("Ask for more time"), () => anant.dialogs.ask_for_time(task, frm.doc.exp_end_date).then(done), group);
		if (p.features.enable_handover && !p.open_requests.handover) {
			if (p.is_owner) frm.add_custom_button(__("Hand over task"), () => anant.dialogs.hand_over(task).then(done), group);
			frm.add_custom_button(__("Leave this task"), () => anant.dialogs.leave(task, p.is_owner, p.exit_checklist).then(done), group);
		}
	}

	// One primary button for the forward step; ERPNext's Actions menu still has every step.
	const forward = (p.transitions || []).find((t) => !["Changes needed", "Cancelled"].includes(t.stage));
	if (forward && open && !p.stopped_by && p.is_member) {
		frm.add_custom_button(__(forward.action), () => {
			if (forward.open_review) return anant.dialogs.submit_for_review(task, forward.action).then(done);
			anant.call("task.move", { task, action: forward.action }).then(done);
		}).addClass("btn-primary");
	}
};

anant.task_form.panel = (frm, p) => {
	const field = frm.get_field("anant_panel");
	if (!field) return;
	const task = frm.doc.name;
	const done = () => anant.task_form.reload(frm);
	const can_decide = p.duties.includes(anant.DUTY.DECIDE);

	const rounds = p.rounds.length
		? p.rounds
				.map(
					(r) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${__("Review round {0}", [r.round_no])} ·
					<span class="indicator-pill ${r.status === "Approved" ? "green" : r.status === "Sent back" ? "orange" : "purple"}">${__(r.status)}</span></div>
				<div class="anant-item-meta">${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} ${anant.ui.ago(r.submitted_on)}</div>
				${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
				${r.recommendation ? `<div class="anant-item-meta">${__("{0} recommended: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>` : ""}
				${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}
				${r.decision ? `<div class="anant-item-meta">${__("{0} decided: {1}", [anant.esc(r.decided_by_name), __(r.decision)])}</div>` : ""}
				${r.decision_notes ? `<div class="anant-quote">${anant.esc(r.decision_notes)}</div>` : ""}
			</div></div>`
				)
				.join("")
		: anant.ui.empty(__("No review rounds yet. A round opens when the task is submitted."));

	const check_row = (c) => {
		const btns = [];
		const mine = c.inspector === frappe.session.user;
		if (c.status === "Open" && mine) btns.push(`<button class="btn btn-xs btn-primary" data-act="record" data-dt="${c.doctype}" data-name="${c.name}">${__("Record")}</button>`);
		if (c.status === "Planned" && can_decide) btns.push(`<button class="btn btn-xs btn-default" data-act="remove" data-dt="${c.doctype}" data-name="${c.name}">${__("Remove")}</button>`);
		if (["Planned", "Open"].includes(c.status) && can_decide) btns.push(`<button class="btn btn-xs btn-default" data-act="assign" data-dt="${c.doctype}" data-name="${c.name}">${__("Change person")}</button>`);
		const tone = { Passed: "green", Failed: "red", Open: "blue", Planned: "gray", "Re-checked": "green" }[c.status] || "gray";
		return `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title"><a href="/app/${frappe.router.slug(c.doctype)}/${c.name}">${__(c.kind === "Safety" ? "Safety check" : "Quality check")}: ${anant.esc(c.template)}</a>
			<span class="indicator-pill ${tone}">${__(c.status)}</span>${c.stop_work ? ` <span class="indicator-pill red">${__("Work stopped")}</span>` : ""}</div>
			<div class="anant-item-meta">${c.inspector ? anant.esc(c.inspector_name) : __("No one assigned yet")}
			${c.due_date ? " · " + __("Due {0}", [anant.ui.date(c.due_date)]) : ""}${c.recheck_of ? " · " + __("Re-check of {0}", [c.recheck_of]) : ""}</div>
			</div><div class="anant-item-actions">${btns.join("")}</div></div>`;
	};
	const checks_on = p.features.enable_quality_checks || p.features.enable_safety_checks;
	const add_btn = can_decide && checks_on && p.templates.length
		? `<button class="btn btn-xs btn-default" data-act="add">${__("Add check")}</button>` : "";
	const checks_html = checks_on
		? anant.ui.section(__("Checks for this task"),
			p.checks.length ? p.checks.map(check_row).join("") : anant.ui.empty(__("No checks planned for this task.")), add_btn)
		: "";

	field.$wrapper.html(`<div class="anant-page">
		${p.features.enable_reviews ? anant.ui.section(__("Reviews"), rounds) : ""}
		${checks_html}
		<div class="anant-placeholder">${__("Performance points: coming later.")}</div></div>`);

	field.$wrapper.find("[data-act]").on("click", function () {
		const $b = $(this);
		const dt = $b.data("dt");
		const name = $b.data("name");
		switch ($b.data("act")) {
			case "record":
				return anant.dialogs.record_check(dt, name).then(done);
			case "remove":
				return anant.call("task.remove_check", { doctype: dt, name }, $b).then(done);
			case "assign":
				return anant.get("task.inspector_options", { doctype: dt, name }).then((opts) => {
					if (!opts.length) return frappe.msgprint(__("No one with this duty can see the project."));
					frappe.prompt(
						[
							{ fieldtype: "Select", fieldname: "inspector", label: __("Person"), reqd: 1,
								options: opts.map((o) => ({ value: o.user, label: o.name })) },
							{ fieldtype: "Date", fieldname: "due_date", label: __("Due") },
						],
						(v) => anant.call("task.assign_check", { doctype: dt, name, ...v }).then(done),
						__("Who carries out this check?"),
						__("Save")
					);
				});
			case "add":
				return frappe.prompt(
					[{ fieldtype: "Select", fieldname: "template", label: __("Check"), reqd: 1,
						options: p.templates
							.filter((t) => (t.check_type === "Safety" ? p.features.enable_safety_checks : p.features.enable_quality_checks))
							.map((t) => ({ value: t.name, label: `${__(t.check_type)}: ${t.name}` })) }],
					(v) => anant.call("task.add_check", { task, template: v.template }).then(done),
					__("Add a check"),
					__("Add")
				);
		}
	});
};
