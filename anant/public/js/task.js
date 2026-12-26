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
				"The Anant panel could not be loaded for this task. The form remains usable. Reload the page to try again."
			)}</div></div>`).prependTo(frm.layout.wrapper);
		});
};

anant.task_form.reload = (frm) => frm.reload_doc();

// A new task needs a Task Owner before it can be saved (copies from templates and imports are exempt).
anant.task_form.new_notice = (frm, may_assign = true) => {
	if (frm.__anant_section) frm.__anant_section.remove();
	if (frm.doc.is_template) return;
	const text = may_assign
		? __("A Task Owner is required. Open the Users tab and add a row with the role Owner before saving.")
		: __("You will be assigned as the Task Owner. A project manager can assign additional users later.");
	frm.__anant_section = $(`<div class="anant-form-panel"><div class="anant-banner" role="status">${text}</div></div>`).prependTo(frm.layout.wrapper);
};

anant.task_form.track = (frm, p) => {
	const stopped = p.stopped_by
		? `<div class="anant-banner is-red" role="alert">${__(
				"Stop Work Order in force under safety inspection {0}. The task cannot progress until a safety re-inspection is passed.",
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
			pt.project_remaining != null ? __("Project points remaining: {0}", [pt.project_remaining]) : "",
		].filter(Boolean).join(" · ")}</div>`
		: "";
	const remarks = p.feedback
		? anant.ui.feedback(p.feedback)
		: p.amendment_remarks
		? `<div class="anant-callout is-amber"><div class="anant-callout-title">${__("Amendment Remarks")}</div><div>${anant.esc(p.amendment_remarks)}</div></div>`
		: "";
	const no_owner = !p.has_owner && p.stage === "Not started"
		? `<div class="anant-banner" role="status">${__("No Task Owner assigned. Assign a Task Owner in the Users tab before work can start.")}</div>`
		: "";
	const html = `<div class="anant-form-panel">${stopped}${site_alerts}${no_owner}
		<div class="anant-form-bar"><div>${anant.ui.state_pill(p.display_state || p.stage, p.states)}
		${anant.ui.level_badge(p.review_level)} ${anant.ui.rework_badge(p.rework_count)} ${anant.ui.blocked_badge(p.blocked_by)}</div>
		<button class="btn btn-xs btn-default" data-anant-drawer>${__("Quick View")}</button></div>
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
			__("Collaboration, Deadline Extension, Task Handover and Exit Task are disabled. An Anant administrator can enable them in Anant Settings > Features."),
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
			frm.add_custom_button(__("Request Collaboration"), () => { anant.dialogs.ask_for_help(task, me && me.share).then(done); }, group);
		if (p.is_member && f.enable_extensions && !p.open_requests.extension)
			frm.add_custom_button(__("Deadline Extension"), () => { anant.dialogs.ask_for_time(task, frm.doc.exp_end_date).then(done); }, group);
		if (p.is_member && f.enable_handover && !p.open_requests.handover)
			frm.add_custom_button(__("Exit Task"), () => { anant.dialogs.leave(task, p.exit_checklist).then(done); }, group);
		// Only people with the "Nominate hand over" permission hand a task over to someone else.
		if (p.can_handover && f.enable_handover && !p.open_requests.handover)
			frm.add_custom_button(__("Task Handover"), () => { anant.dialogs.hand_over(task, p.team).then(done); }, group);
	}

	// The forward step as the main button. The other steps are in the standard Actions menu, which
	// lists every workflow step.
	if (!open || p.stopped_by) return;
	const forward = anant.ui.forward_step(p.transitions || []);
	if (forward) frm.add_custom_button(__(forward.action), () => { anant.dialogs.run_step(task, forward).then(done); }).addClass("btn-primary");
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
				<div class="anant-item-title">${__("Review Round {0}", [r.round_no])} ·
					<span class="indicator-pill ${r.status === "Approved" ? "green" : r.status === "Sent back" ? "orange" : "purple"}">${__(r.status)}</span></div>
				<div class="anant-item-meta">${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} ${anant.ui.ago(r.submitted_on)}</div>
				${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
				${anant.ui.review_steps(r.steps)}
				${(r.steps || []).length ? "" : `
				${r.recommendation ? `<div class="anant-item-meta">${__("Recommendation by {0}: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>` : ""}
				${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}
				${r.decision ? `<div class="anant-item-meta">${__("Decision by {0}: {1}", [anant.esc(r.decided_by_name), __(r.decision)])}</div>` : ""}
				${r.decision_notes ? `<div class="anant-quote">${anant.esc(r.decision_notes)}</div>` : ""}`}
			</div></div>`
				)
				.join("")
		: anant.ui.empty(__("No review rounds. A review round is created when the task is submitted for review."));

	const check_row = (c) => {
		const manager = manages(c.kind);
		const attrs = (act, name = c.name) => `data-act="${act}" data-dt="${anant.esc(c.doctype)}" data-name="${anant.esc(name)}"`;
		const button = (label, act) => `<button type="button" class="btn btn-xs btn-default" ${attrs(act)}>${label}</button>`;
		// one button for what comes next, the rest in the menu
		let main = "";
		const items = [];
		if (["Open", "Postponed"].includes(c.status) && c.can_record) main = button(__("Record Results"), "record");
		else if (c.can_recheck) main = button(__("Re-inspect"), "recheck");
		if (["Open", "Postponed"].includes(c.status) && manager) items.push({ label: __("Assign Inspector"), attrs: attrs("assign") });
		if (c.status === "Open" && (manager || c.can_record)) items.push({ label: __("Postpone"), attrs: attrs("postpone") });
		if (["Open", "Postponed"].includes(c.status) && manager) items.push({ label: __("Waive"), attrs: attrs("waive") });
		if (c.can_raise_action) items.push({ label: __("Raise Corrective Action"), attrs: attrs("action") });
		if (c.quality_action) items.push({ label: __("Corrective Measures"), attrs: attrs("fixes", c.quality_action) });
		if (["Passed", "Failed", "Re-inspected", "Waived"].includes(c.status)) items.push({ label: __("Print Certificate"), attrs: attrs("print") });
		if (c.status === "Planned" && manager) items.push({ label: __("Remove"), attrs: attrs("remove") });
		if (c.can_stop) items.push({ label: __("Issue Stop Work Order"), attrs: attrs("stop"), danger: true });
		const tone = { Passed: "green", Failed: "red", Open: "blue", Planned: "gray", Postponed: "orange", Waived: "gray", "Re-inspected": "green" }[c.status] || "gray";
		return anant.ui.item(
			`<a href="/desk/${frappe.router.slug(c.doctype)}/${encodeURIComponent(c.name)}">${anant.esc(c.template)}</a>
			<span class="indicator-pill ${tone} anant-pill">${__(c.status)}</span>${c.stop_work ? ` <span class="indicator-pill red anant-pill">${__("Work Stopped")}</span>` : ""}`,
			[
				__(c.kind === "Safety" ? "Safety inspection" : "Quality inspection"),
				c.inspector ? anant.esc(c.inspector_name) : __("Unassigned"),
				c.due_date ? __("Due {0}", [anant.ui.date(c.due_date)]) : "",
				c.recheck_of ? __("Re-inspection of {0}", [anant.esc(c.recheck_of)]) : "",
			].filter(Boolean).join(" · "),
			main || items.length ? anant.ui.row_actions(main, items, c.template) : ""
		);
	};
	const checks_on = p.features.enable_quality_checks || p.features.enable_safety_checks;
	const add_btn = checks_on && p.templates.length
		? `<button type="button" class="btn btn-xs btn-default" data-act="add">${__("Add Inspection")}</button>` : "";
	const checks_html = checks_on
		? anant.ui.section(__("Inspections"),
			p.checks.length ? p.checks.map(check_row).join("") : anant.ui.empty(__("No inspections are planned for this task.")), add_btn)
		: "";

	field.$wrapper.html(`<div class="anant-page">
		${p.features.enable_reviews ? anant.ui.section(__("Reviews"), rounds) : ""}
		${checks_html}</div>`);

	field.$wrapper.find("[data-act]").on("click", function (e) {
		e.preventDefault();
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
			case "print":
				return window.open(anant.ui.certificate_url({ doctype: dt, name }), "_blank", "noopener");
			case "remove":
				return anant.call("task.remove_check", { doctype: dt, name }, $b).then(done);
			case "assign":
				return anant.get("task.inspector_options", { doctype: dt, name }).then((opts) => {
					if (!opts.length) return frappe.msgprint(__("No user with the required permission has access to this project."));
					frappe.prompt(
						[
							{ fieldtype: "Select", fieldname: "inspector", label: __("Inspector"), reqd: 1,
								options: opts.map((o) => ({ value: o.user, label: o.name })) },
							{ fieldtype: "Date", fieldname: "due_date", label: __("Due Date") },
						],
						(v) => anant.call("task.assign_check", { doctype: dt, name, ...v }).then(done),
						__("Assign Inspector"),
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
					__("Add Inspection"),
					__("Add")
				);
		}
	});
};
