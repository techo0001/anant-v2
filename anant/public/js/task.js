// Anant on the standard Task form: stage track, Task menu, next step button, reviews and checks tab.
// No form override: this only adds to the standard form.

frappe.ui.form.on("Task", {
	refresh(frm) {
		if (!window.anant) return;
		// Picking the Task Owner and collaborators takes the "Assign task users" permission.
		const may_assign = anant.can("ASSIGN") || frappe.session.user === "Administrator";
		frm.set_df_property("anant_team", "read_only", may_assign ? 0 : 1);
		if (frm.is_new()) return anant.task_form.new_notice(frm, may_assign);
		anant.task_form.load(frm);
	},
});

frappe.provide("anant.task_form");

// the standard Actions menu lists every workflow step the person's roles allow. Anant narrows that to
// the steps that are theirs on this task (a task user cannot cancel someone else's task or approve
// their own work). Only Task is affected; the server checks the same rules on save.
if (frappe.workflow && !frappe.workflow.__anant_wrapped) {
	const base = frappe.workflow.get_transitions;
	frappe.workflow.get_transitions = function (doc) {
		const all = base.apply(this, arguments);
		if (!doc || doc.doctype !== "Task" || doc.__islocal || !window.anant) return all;
		return Promise.all([all, anant.get("task.allowed_steps", { task: doc.name }).catch(() => null)]).then(
			([list, allowed]) => (allowed ? (list || []).filter((t) => allowed.includes(t.action)) : list)
		);
	};
	frappe.workflow.__anant_wrapped = true;
}

anant.task_form.load = (frm) => {
	anant
		.get("task.panel", { task: frm.doc.name })
		.then((p) => {
			frm.__anant = p;
			anant.task_form.track(frm, p);
			anant.task_form.menu(frm, p);
			anant.task_form.panel(frm, p);
		})
		.catch((e) => {
			console.error(e);
			if (frm.__anant_section) frm.__anant_section.remove();
			frm.__anant_section = $(`<div class="anant-form-panel"><div class="anant-banner" role="status">${__(
				"Anant could not load its panel for this task. The form still works; reload the page to try again."
			)}</div></div>`).prependTo(frm.layout.wrapper);
		});
};

anant.task_form.reload = (frm) => frm.reload_doc();

// A new task needs a Task Owner before it can be saved (copies from templates and imports are exempt).
anant.task_form.new_notice = (frm, may_assign = true) => {
	if (frm.__anant_section) frm.__anant_section.remove();
	if (frm.doc.is_template) return;
	const text = may_assign
		? __("Set a Task Owner before saving: open the Users tab and add a row with role Owner. Anant needs an owner to track this task.")
		: __("You will be the Task Owner of this task. A project manager can add other people later.");
	frm.__anant_section = $(`<div class="anant-form-panel"><div class="anant-banner" role="status">${text}</div></div>`).prependTo(frm.layout.wrapper);
};

anant.task_form.track = (frm, p) => {
	const stopped = p.stopped_by
		? `<div class="anant-banner is-red" role="alert">${__(
				"Work is stopped by safety inspection {0}. A safety re-inspection has to pass before the task can move.",
				[`<a href="/desk/anant-safety-inspection/${p.stopped_by}">${p.stopped_by}</a>`]
		  )}</div>`
		: "";
	// Techo Solar alerts at the task's plant site (shown when task sync with Techo Solar is on)
	const site_alerts = (p.site_alerts || [])
		.map((a) => {
			const links = a.names
				.map((n) => `<a href="/desk/${frappe.router.slug(a.doctype)}/${encodeURIComponent(n)}">${anant.esc(n)}</a>`)
				.join(", ");
			return `<div class="anant-banner${a.colour === "red" ? " is-red" : ""}" role="alert">${anant.esc(a.label)}: ${links}</div>`;
		})
		.join("");
	// Techo EPS points on the task (shown when sync with Techo EPS is on)
	const pt = p.points;
	const points = pt
		? `<div class="anant-form-points text-muted small">${[
			pt.additional_points ? __("Additional points: {0}", [pt.additional_points]) : "",
			pt.earned ? __("Points earned: {0}", [pt.earned]) : "",
			pt.project_remaining != null ? __("Project points left: {0}", [pt.project_remaining]) : "",
		].filter(Boolean).join(" · ")}</div>`
		: "";
	const remarks = p.feedback
		? anant.ui.feedback(p.feedback)
		: p.amendment_remarks
		? `<div class="anant-callout is-amber"><div class="anant-callout-title">${__("Amendment Remarks")}</div><div>${anant.esc(p.amendment_remarks)}</div></div>`
		: "";
	const no_owner = !p.has_owner && p.stage === "Not started"
		? `<div class="anant-banner" role="status">${__("No Task Owner yet. Work cannot start until one is set in the Users tab.")}</div>`
		: "";
	const html = `<div class="anant-form-panel">${stopped}${site_alerts}${no_owner}
		<div class="anant-form-bar"><div>${anant.ui.state_pill(p.display_state || p.stage, p.states)}
		${anant.ui.level_badge(p.review_level)} ${anant.ui.rework_badge(p.rework_count)} ${anant.ui.blocked_badge(p.blocked_by)}</div>
		<button class="btn btn-xs btn-default" data-anant-drawer>${__("Quick view")}</button></div>
		${p.states ? anant.ui.track(p.display_state, p.states) : anant.ui.track(p.stage)}${points}${remarks}
		${(p.waits_for || []).length || (p.needed_by || []).length ? `<div class="anant-form-deps">${anant.ui.dependency_list(p)}</div>` : ""}</div>`;
	frm.dashboard.clear_headline && frm.dashboard.clear_headline();
	if (frm.__anant_section) frm.__anant_section.remove();
	frm.__anant_section = $(html).prependTo(frm.layout.wrapper);
	frm.__anant_section.find("[data-anant-drawer]").on("click", () =>
		anant.drawer.open(frm.doc.name, { on_change: () => anant.task_form.reload(frm) })
	);
};

anant.task_form.menu = (frm, p) => {
	const group = __("Task");
	const task = frm.doc.name;
	const done = () => anant.task_form.reload(frm);
	const me = p.team.find((m) => m.user === frappe.session.user);
	const open = !["Done", "Cancelled"].includes(p.stage);

	const f = p.features;
	const can_act = p.is_member || p.can_decide || p.can_handover || p.is_admin;
	// the intro bar shows on every tab; the form's dashboard now sits in the Connections tab
	if (can_act && open && !f.enable_collaboration && !f.enable_extensions && !f.enable_handover) {
		frm.set_intro(
			__("Collaboration, Ask for more time, Hand over and Leave this task are switched off. An Anant administrator can turn them on in Anant Settings > Features."),
			"yellow"
		);
		frm.__anant_intro = true;
	} else if (frm.__anant_intro) {
		frm.set_intro();
		frm.__anant_intro = false;
	}
	if (can_act && open) {
		// Request collaboration works for the team and for managers not on it. The other requests are the
		// team's own, so a manager who is not on the team does not see them.
		if (f.enable_collaboration)
			frm.add_custom_button(__("Request collaboration"), () => { anant.dialogs.ask_for_help(task, me && me.share).then(done); }, group);
		if (p.is_member && f.enable_extensions && !p.open_requests.extension)
			frm.add_custom_button(__("Ask for more time"), () => { anant.dialogs.ask_for_time(task, frm.doc.exp_end_date).then(done); }, group);
		if (p.is_member && f.enable_handover && !p.open_requests.handover)
			frm.add_custom_button(__("Leave this task"), () => { anant.dialogs.leave(task, p.exit_checklist).then(done); }, group);
		// Only people with the "Nominate hand over" permission hand a task over to someone else.
		if (p.can_handover && f.enable_handover && !p.open_requests.handover)
			frm.add_custom_button(__("Hand over task"), () => { anant.dialogs.hand_over(task, p.team).then(done); }, group);
	}

	// The forward step as the main button, other steps under "Next step". the standard Actions
	// menu still lists every workflow step.
	if (!open || p.stopped_by) return;
	const steps = p.transitions || [];
	const forward = anant.ui.forward_step(steps);
	const run = (t) => anant.dialogs.run_step(task, t).then(done);
	if (forward) frm.add_custom_button(__(forward.action), () => { run(forward); }).addClass("btn-primary");
	steps
		.filter((t) => t !== forward)
		.forEach((t) => frm.add_custom_button(__(t.action), () => { run(t); }, __("Next step")));
};

anant.task_form.panel = (frm, p) => {
	const field = frm.get_field("anant_panel");
	if (!field) return;
	const task = frm.doc.name;
	const done = () => anant.task_form.reload(frm);
	const can_decide = p.access.includes(anant.ACCESS.DECIDE);
	const manages = (kind) => !!(p.can_manage_checks || {})[kind] || can_decide;

	const rounds = p.rounds.length
		? p.rounds
				.map(
					(r) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${__("Review round {0}", [r.round_no])} ·
					<span class="indicator-pill ${r.status === "Approved" ? "green" : r.status === "Sent back" ? "orange" : "purple"}">${__(r.status)}</span></div>
				<div class="anant-item-meta">${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} ${anant.ui.ago(r.submitted_on)}</div>
				${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
				${anant.ui.review_steps(r.steps)}
				${(r.steps || []).length ? "" : `
				${r.recommendation ? `<div class="anant-item-meta">${__("{0} recommended: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>` : ""}
				${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}
				${r.decision ? `<div class="anant-item-meta">${__("{0} decided: {1}", [anant.esc(r.decided_by_name), __(r.decision)])}</div>` : ""}
				${r.decision_notes ? `<div class="anant-quote">${anant.esc(r.decision_notes)}</div>` : ""}`}
			</div></div>`
				)
				.join("")
		: anant.ui.empty(__("No review rounds yet. A round opens when the task is submitted."));

	const check_row = (c) => {
		const btns = [];
		const manager = manages(c.kind);
		if (["Open", "Postponed"].includes(c.status) && c.can_record) btns.push(`<button class="btn btn-xs btn-primary" data-act="record" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Record")}</button>`);
		if (c.status === "Planned" && manager) btns.push(`<button class="btn btn-xs btn-default" data-act="remove" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Remove")}</button>`);
		if (c.status === "Open" && c.can_record && !manager)
			btns.push(`<button class="btn btn-xs btn-default" data-act="postpone" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Postpone")}</button>`);
		if (["Open", "Postponed"].includes(c.status) && manager) {
			btns.push(`<button class="btn btn-xs btn-default" data-act="assign" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Reassign")}</button>`);
			if (c.status === "Open") btns.push(`<button class="btn btn-xs btn-default" data-act="postpone" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Postpone")}</button>`);
			btns.push(`<button class="btn btn-xs btn-default" data-act="waive" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Waive")}</button>`);
		}
		if (["Passed", "Failed", "Re-inspected", "Waived"].includes(c.status))
			btns.push(`<a class="btn btn-xs btn-default" target="_blank" rel="noopener" href="${anant.ui.certificate_url(c)}">${__("Print PDF")}</a>`);
		if (c.can_recheck) btns.push(`<button class="btn btn-xs btn-primary" data-act="recheck" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Re-inspect")}</button>`);
		if (c.can_raise_action) btns.push(`<button class="btn btn-xs btn-default" data-act="action" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(c.name)}">${__("Raise corrective action")}</button>`);
		if (c.can_stop) btns.push(`<button class="btn btn-xs btn-danger" data-act="stop" data-name="${anant.esc(c.name)}">${__("Stop work")}</button>`);
		if (c.quality_action) btns.push(`<button class="btn btn-xs btn-default" data-act="fixes" data-name="${anant.esc(c.quality_action)}">${__("Fixes")}</button>`);
		const tone = { Passed: "green", Failed: "red", Open: "blue", Planned: "gray", Postponed: "orange", Waived: "gray", "Re-inspected": "green" }[c.status] || "gray";
		return `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title"><a href="/desk/${frappe.router.slug(c.doctype)}/${encodeURIComponent(c.name)}">${__(c.kind === "Safety" ? "Safety inspection" : "Quality inspection")}: ${anant.esc(c.template)}</a>
			<span class="indicator-pill ${tone}">${__(c.status)}</span>${c.stop_work ? ` <span class="indicator-pill red">${__("Work stopped")}</span>` : ""}</div>
			<div class="anant-item-meta">${c.inspector ? anant.esc(c.inspector_name) : __("No one assigned yet")}
			${c.due_date ? " · " + __("Due {0}", [anant.ui.date(c.due_date)]) : ""}${c.recheck_of ? " · " + __("Re-inspection of {0}", [anant.esc(c.recheck_of)]) : ""}</div>
			</div><div class="anant-item-actions">${btns.join("")}</div></div>`;
	};
	const checks_on = p.features.enable_quality_checks || p.features.enable_safety_checks;
	const add_btn = checks_on && p.templates.length
		? `<button class="btn btn-xs btn-default" data-act="add">${__("Add inspection")}</button>` : "";
	const checks_html = checks_on
		? anant.ui.section(__("Inspections for this task"),
			p.checks.length ? p.checks.map(check_row).join("") : anant.ui.empty(__("No inspections planned for this task.")), add_btn)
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
			case "postpone":
				return anant.dialogs.postpone_check(dt, name).then(done);
			case "waive":
				return anant.dialogs.waive_check(dt, name).then(done);
			case "fixes":
				return anant.dialogs.fixes(name).then(done);
			case "recheck":
				return anant.call("task.recheck", { doctype: dt, name }, $b).then(done);
			case "action":
				return anant.call("task.corrective_action", { doctype: dt, name }, $b).then((r) => frappe.set_route("Form", "Quality Action", r.name));
			case "stop":
				return anant.dialogs.stop_work(name).then(done);
			case "remove":
				return anant.call("task.remove_check", { doctype: dt, name }, $b).then(done);
			case "assign":
				return anant.get("task.inspector_options", { doctype: dt, name }).then((opts) => {
					if (!opts.length) return frappe.msgprint(__("No one with this permission can see the project."));
					frappe.prompt(
						[
							{ fieldtype: "Select", fieldname: "inspector", label: __("Person"), reqd: 1,
								options: opts.map((o) => ({ value: o.user, label: o.name })) },
							{ fieldtype: "Date", fieldname: "due_date", label: __("Due") },
						],
						(v) => anant.call("task.assign_check", { doctype: dt, name, ...v }).then(done),
						__("Who carries out this inspection?"),
						__("Save")
					);
				});
			case "add":
				return frappe.prompt(
					[{ fieldtype: "Select", fieldname: "template", label: __("Inspection"), reqd: 1,
						options: p.templates
							.filter((t) => (t.check_type === "Safety" ? p.features.enable_safety_checks : p.features.enable_quality_checks))
							.map((t) => ({ value: t.name, label: `${__(t.check_type)}: ${t.name}` })) }],
					(v) => anant.call("task.add_check", { task, template: v.template }).then(done),
					__("Add an inspection"),
					__("Add")
				);
		}
	});
};
