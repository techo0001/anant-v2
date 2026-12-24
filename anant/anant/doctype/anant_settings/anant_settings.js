// Anant Settings: everything Anant is set up with, in one place.
// - Workflows: which Task workflow is in use, what each state means to Anant, and switching to
//   another one. Workflows themselves are built and edited in the Workflow builder.
// - Features and Companies: Anant's own switches, and each company's own settings.
// - Connections: the standard screens where the rest is set (permissions, templates, service levels).
frappe.ui.form.on("Anant Settings", {
	refresh(frm) {
		// only people who may set Anant up (their own permission, or covering for someone who has it)
		if (window.anant && anant.can && !anant.can("SETUP") && frappe.session.user !== "Administrator") {
			frappe.show_alert({ message: __("You do not have permission to open Anant Settings."), indicator: "orange" });
			frappe.set_route("anant");
			return;
		}
		anant_workflows(frm);
		anant_company_settings(frm);
		anant_standard_screens(frm);
		anant_connected_apps(frm);
	},
	after_save(frm) {
		// Show or hide the Review Queue and inspection screens in the sidebar straight away, without a reload.
		const boot = (frappe.boot.anant = frappe.boot.anant || { access: [], features: {} });
		boot.features = boot.features || {};
		for (const key of ["enable_reviews", "enable_quality_checks", "enable_safety_checks"]) boot.features[key] = !!frm.doc[key];
		if (window.anant && anant.ui && anant.ui.hide_switched_off) anant.ui.hide_switched_off();
	},
});

// ---------------------------------------------------------------- Connected apps

// Each connected Techo app: installed or not, and whether both sides allow the link. A link runs
// only while the switch here and the app's own switch for Anant are both on.
const anant_connected_apps = (frm) => {
	const field = frm.get_field("connected_apps_html");
	if (!field || !window.anant || !anant.call) return;
	anant.get("settings.connected_apps").then((apps) => {
		const state = (a) => {
			if (!a.installed) return `<span class="indicator-pill gray">${__("Not installed")}</span>`;
			if (a.linked) return `<span class="indicator-pill green">${__("In sync")}</span>`;
			if (!a.anant_on) return `<span class="indicator-pill orange">${__("Switched off here")}</span>`;
			return `<span class="indicator-pill orange">${__("Switched off in {0}", [anant_esc(a.label)])}</span>`;
		};
		// what the other app's last catch-up made (it also tells the System Managers)
		const caught = (a) =>
			(a.catch_ups || [])
				.map((c) => `<div class="small text-muted">${__("{0}, {1}: {2}", [
					anant_esc(c.by),
					anant_esc(frappe.datetime.str_to_user(c.on)),
					anant_esc(Object.entries(c.made || {}).map(([what, n]) => `${n} ${what}`).join(", ")),
				])}</div>`)
				.join("");
		field.$wrapper.html(`<div class="table-responsive"><table class="table table-sm">
			<thead><tr><th>${__("App")}</th><th>${__("Status")}</th><th>${__("Last catch-up")}</th></tr></thead>
			<tbody>${apps.map((a) => `<tr><td>${anant_esc(a.label)}</td><td>${state(a)}</td><td>${caught(a)}</td></tr>`).join("")}</tbody></table></div>
			<p class="text-muted small">${__("An app installed later, or a link switched back on, catches up by itself, and System Managers are told what it made. Sync now brings both sides up to date again, in the background.")}</p>
			<button class="btn btn-xs btn-default" data-sync-now ${apps.some((a) => a.linked) ? "" : "disabled"}>${__("Sync now")}</button>`);
		field.$wrapper.find("[data-sync-now]").on("click", function () {
			anant.call("settings.sync_connected_apps", {}, this).then((started) =>
				frappe.show_alert({ message: __("Syncing with {0}.", [started.length ? started.join(", ") : __("no app")]), indicator: "green" })
			);
		});
	});
};

const anant_esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

// ---------------------------------------------------------------- Workflows

const anant_workflows = (frm) => {
	const field = frm.get_field("workflows_html");
	if (!field || !window.anant || !anant.call) return;
	const $p = field.$wrapper;
	const render = () => anant.get("settings.workflow_state").then((s) => anant_workflows_panel($p, s, render));
	render();
};

const anant_problems_html = (problems) => `<div class="anant-banner" role="status"><strong>${__("Fix these in the Workflow builder before using this workflow:")}</strong>
	<ul>${problems.map((p) => `<li>${anant_esc(p)}</li>`).join("")}</ul></div>`;

const anant_workflows_panel = ($p, s, render) => {
	const badge = (w) => {
		if (w.is_active) return `<span class="indicator-pill green">${__("Enabled")}</span>`;
		if (w.loaded) return `<span class="indicator-pill blue">${__("Loaded")}</span>`;
		return `<span class="indicator-pill gray">${__("Not loaded")}</span>`;
	};
	const flags = (w) => `${w.unset ? `<span class="indicator-pill orange">${__("{0} states not set up", [w.unset])}</span>` : ""}
		${w.broken.length ? `<span class="indicator-pill red">${__("Cannot run here")}</span>` : ""}`;
	// one line about the workflow: how many states, review levels and inspection steps it has
	const summary = (w) => {
		const st = w.states || [];
		const parts = [__("{0} states", [st.length])];
		const levels = st.filter((x) => x.open_review).length;
		if (levels) parts.push(levels === 1 ? __("1 review level") : __("{0} review levels", [levels]));
		const checks = st.filter((x) => x.checks_must_pass).length;
		if (checks) parts.push(checks === 1 ? __("inspections at 1 state") : __("inspections at {0} states", [checks]));
		return parts.join(" · ");
	};
	// the states in the order work moves through them, with what each means and who acts
	const states_table = (w) => {
		const st = [...(w.states || [])].sort((a, b) => (a.flow_index ?? 0) - (b.flow_index ?? 0));
		return `<div class="anant-table-wrap"><table class="table table-sm anant-state-table">
			<thead><tr><th>${__("State")}</th><th>${__("Meaning in Anant")}</th><th>${__("Who acts")}</th><th>${__("Leads to")}</th></tr></thead>
			<tbody>${st.map((x) => `<tr class="${x.reachable === false ? "anant-row-faded" : ""}">
				<td><span class="indicator-pill ${anant_esc(x.color || "gray")}">${anant_esc(x.name)}</span>
					${x.reachable === false ? `<div class="small text-muted">${__("No step leads here")}</div>` : ""}</td>
				<td>${x.meaning ? anant_esc(__(x.meaning)) + (w.loaded ? "" : ` <span class="text-muted small">(${__("suggested")})</span>`)
					: `<span class="text-warning">${__("Not set: Meaning in Anant")}</span>`}</td>
				<td>${(x.roles || []).length && !x.is_closed && !x.is_cancelled ? anant.ui.role_badges(x.roles) : `<span class="text-muted">—</span>`}</td>
				<td class="small">${(x.leads_to || []).length ? x.leads_to.map((n) => anant_esc(n)).join(" · ") : `<span class="text-muted">—</span>`}</td>
			</tr>`).join("")}</tbody></table></div>`;
	};
	const builder = (name) => `/desk/workflow/${encodeURIComponent(name)}`;
	const source = (w) => (w.is_template ? __("Ready-made template") : __("Built in the Workflow builder"));
	const broken_note = (w) => w.broken.length
		? `<div class="text-danger small">${__("{0} step(s) cannot run on this site, so saving tasks can fail.", [w.broken.length])}
			<details><summary>${__("Details")}</summary><ul>${w.broken.map((b) => `<li>${anant_esc(b)}</li>`).join("")}</ul></details></div>`
		: "";
	const copy_btn = (w) => (w.broken.length
		? `<button class="btn btn-xs btn-default" data-copy="${anant_esc(w.name)}">${__("Make a working copy")}</button>` : "");

	const in_use = s.workflows.find((w) => w.is_active);
	const others = s.workflows.filter((w) => !w.is_active && !w.is_template);
	const templates = s.workflows.filter((w) => !w.is_active && w.is_template);

	const banner = s.needs_review.length
		? `<div class="anant-banner" role="status">${__("The workflow {0} has states with no meaning in Anant, or steps that cannot run here. Fix them in the Workflow builder.", [
			s.needs_review.map((w) => `<a href="${builder(w)}"><strong>${anant_esc(w)}</strong></a>`).join(", ")])}</div>`
		: "";

	const current = in_use
		? `<div class="anant-wf-current">
			<div class="anant-wf-head"><div class="anant-item-main">
				<div class="anant-item-title">${anant_esc(in_use.name)} ${badge(in_use)} ${flags(in_use)}</div>
				<div class="anant-item-meta">${source(in_use)} · ${summary(in_use)}</div></div>
				<div class="anant-item-actions">${copy_btn(in_use)}
					<a class="btn btn-xs btn-primary" href="${builder(in_use.name)}">${__("Edit in Workflow builder")}</a></div></div>
			${broken_note(in_use)}
			<p class="text-muted small">${__("What each state means to Anant, the name of each review level, who is told and which steps ask for a reason are set on the workflow itself in the Workflow builder (Meaning in Anant, Review level name, Tell managers, Reason needed). Anant reads them from there.")}</p>
			<details class="anant-wf-states"><summary>${__("Show states ({0})", [(in_use.states || []).length])}</summary>${states_table(in_use)}</details>
		</div>`
		: anant.ui.empty(__("No task workflow is in use yet. Enable one below, or use a ready-made template. Until then, stages follow the task status."));

	const rows = (list, actions) => list.map((w) => `<tr data-wf-row="${anant_esc(w.name)}">
			<td><a href="#" data-toggle-states="${anant_esc(w.name)}">${anant_esc(w.name)}</a>
				<div class="anant-item-meta">${summary(w)}</div>${broken_note(w)}</td>
			<td>${badge(w)} ${flags(w)}</td>
			<td class="text-right"><div class="anant-row-actions">${actions(w)}</div></td>
		</tr>
		<tr data-states-for="${anant_esc(w.name)}" hidden><td colspan="3">${states_table(w)}</td></tr>`).join("");
	const table = (list, actions) => `<div class="anant-table-wrap"><table class="table table-sm anant-wf-table">
		<tbody>${rows(list, actions)}</tbody></table></div>`;

	const others_html = others.length
		? table(others, (w) => `<button class="btn btn-xs btn-default" data-enable="${anant_esc(w.name)}">${__("Enable")}</button>
			${copy_btn(w)}<a class="btn btn-xs btn-default" href="${builder(w.name)}">${__("Edit")}</a>`)
		: `<p class="text-muted">${__("No other task workflows. Create one in the Workflow builder, or start from a ready-made template.")}</p>`;
	const templates_html = templates.length
		? `<details class="anant-wf-templates"><summary>${__("Ready-made templates ({0})", [templates.length])}</summary>
			<p class="text-muted small">${__("Starting points that come with Anant. To change one, open it in the Workflow builder and use Duplicate; the original stays as it is.")}</p>
			${table(templates, (w) => `<a class="btn btn-xs btn-default" href="${builder(w.name)}">${__("Open to duplicate")}</a>
				<button class="btn btn-xs btn-default" data-enable="${anant_esc(w.name)}">${__("Enable as it is")}</button>`)}
		</details>`
		: "";

	$p.html(banner
		+ anant.ui.section(__("Workflow in use"), current,
			`<a class="btn btn-xs btn-default" href="/desk/workflow/new?document_type=Task">${__("Create new workflow")}</a>`)
		+ anant.ui.section(__("Other task workflows"), others_html + templates_html));

	$p.off("click.anant");
	$p.on("click.anant", "a[href='#']", (e) => e.preventDefault());
	$p.on("click.anant", "[data-toggle-states]", function () {
		const $row = $p.find(`[data-states-for="${CSS.escape(String($(this).data("toggle-states")))}"]`);
		$row.attr("hidden", !$row.attr("hidden"));
	});
	const make_copy = (wf, btn) =>
		frappe.confirm(__("Make an inactive copy of {0} without the steps that cannot run here? The original is not changed.", [anant_esc(wf)]),
			() => anant.call("settings.make_working_copy", { workflow: wf }, btn).then((name) => {
				frappe.show_alert({ message: __("Created {0}. Check its meanings in the Workflow builder, then press Enable.", [anant_esc(name)]), indicator: "green" }, 8);
				render();
			}));
	$p.on("click.anant", "[data-copy]", function () { make_copy(String($(this).data("copy")), this); });
	// Enable: show what would happen first (what stops it, open tasks in states the new workflow
	// does not have), let the administrator pick where those tasks go, then switch.
	$p.on("click.anant", "[data-enable]", function () {
		const wf = String($(this).data("enable"));
		const $btn = $(this);
		anant.get("settings.switch_preview", { workflow: wf }).then((pv) => {
			if (pv.fatal.length) {
				const broken = (s.workflows.find((w) => w.name === wf) || {}).broken || [];
				const d = new frappe.ui.Dialog({ title: __("{0} cannot be enabled yet", [wf]), fields: [{ fieldtype: "HTML", fieldname: "out" }],
					primary_action_label: broken.length ? __("Make a working copy") : __("Close"),
					primary_action() { d.hide(); if (broken.length) make_copy(wf, $btn); } });
				d.get_field("out").$wrapper.html(anant_problems_html(pv.fatal));
				return d.show();
			}
			const fields = [{ fieldtype: "HTML", fieldname: "intro" }];
			pv.conflicts.forEach((c, i) => fields.push({
				fieldtype: "Select", fieldname: "map_" + i, reqd: 1, default: pv.default_state,
				label: __("{0} ({1} open tasks) moves to", [c.state, c.count]),
				options: pv.target_states.map((t) => ({ value: t, label: t })),
			}));
			const d = new frappe.ui.Dialog({
				title: __("Enable {0}", [wf]),
				size: "large",
				fields,
				primary_action_label: __("Enable"),
				secondary_action_label: __("Cancel"),
				secondary_action() { d.hide(); },
				primary_action(v) {
					const mapping = {};
					pv.conflicts.forEach((c, i) => (mapping[c.state] = v["map_" + i]));
					anant.call("settings.enable_workflow", { workflow: wf, state_mapping: JSON.stringify(mapping) }, d.get_primary_btn())
						.then((r) => {
							d.hide();
							frappe.show_alert({ message: __("{0} is now the task workflow. {1} open tasks moved.", [anant_esc(wf), r.migrated || 0]), indicator: "green" }, 8);
							render();
						});
				},
			});
			d.get_field("intro").$wrapper.html(`<p>${__("Only one task workflow runs at a time, so {0} is switched off.", [anant_esc(pv.current_workflow || __("the current one"))])}</p>
				${pv.empty_count ? `<p>${__("{0} open tasks have no state yet and start in {1}.", [pv.empty_count, anant_esc(pv.default_state || "")])}</p>` : ""}
				${pv.conflicts.length ? `<p><b>${__("Move open tasks")}</b>: ${__("these states are not in {0}. Pick where their tasks go.", [anant_esc(wf)])}</p>` : ""}`);
			d.show();
		});
	});
};

// ---------------------------------------------------------------- Companies

const anant_company_settings = (frm) => {
	const field = frm.get_field("company_settings_html");
	if (!field) return;
	const yes = (v) => (Number(v) ? __("Yes") : __("No"));
	Promise.all([
		frappe.db.get_list("Company", { fields: ["name"], limit: 500, order_by: "name asc" }),
		frappe.db.get_list("Anant Company Settings", {
			fields: ["name", "company", "enabled", "handover_needs_approval", "hide_inspector_from_team", "block_start_on_dependencies"],
			limit: 500,
		}),
	]).then(([companies, rows]) => {
		const by_company = Object.fromEntries(rows.map((r) => [r.company, r]));
		const body = companies.map((c) => {
			const s = by_company[c.name];
			const url = `/desk/anant-company-settings/${encodeURIComponent(c.name)}`;
			return s
				? `<tr><td><a href="${url}">${anant_esc(c.name)}</a></td><td>${yes(s.enabled)}</td><td>${yes(s.handover_needs_approval)}</td>
					<td>${yes(s.hide_inspector_from_team)}</td><td>${yes(s.block_start_on_dependencies)}</td>
					<td><a class="btn btn-xs btn-default" href="${url}">${__("Open")}</a></td></tr>`
				: `<tr class="text-muted"><td>${anant_esc(c.name)}</td><td colspan="4">${__("Not set up for Anant yet")}</td>
					<td><button class="btn btn-xs btn-default" data-new-company="${anant_esc(c.name)}">${__("Set up")}</button></td></tr>`;
		}).join("");
		field.$wrapper.html(companies.length
			? `<p class="text-muted">${__("Each company's own settings. Open one to change it.")}</p>
				<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr><th>${__("Company")}</th><th>${__("Uses Anant")}</th><th>${__("Leaving needs approval")}</th>
				<th>${__("Blind audit")}</th><th>${__("Dependencies block start")}</th><th></th></tr></thead>
				<tbody>${body}</tbody></table></div>`
			: `<p class="text-muted">${__("Create a company first.")}</p>`);
		field.$wrapper.find("[data-new-company]").on("click", function () {
			frappe.new_doc("Anant Company Settings", { company: $(this).data("new-company"), enabled: 1 });
		});
	});
};

// ---------------------------------------------------------------- Connections

// Everything else Anant uses is set where it is set for the rest of the site.
const ANANT_STANDARD_SCREENS = [
	{
		group: __("Work"),
		items: [
			["/desk/workflow?document_type=Task", __("Workflow")],
			["/desk/task/view/kanban/Anant%20Stages", __("Stage board")],
			["/desk/anant-deadline-extension-rule", __("Deadline extension rules")],
		],
	},
	{
		group: __("People and permissions"),
		items: [
			["/desk/permission-manager/Anant%20Review%20Round", __("Role Permission Manager")],
			["/desk/role-profile", __("Role Profile")],
			["/desk/user", __("User")],
		],
	},
	{
		group: __("Inspections and waiting times"),
		items: [
			["/desk/quality-inspection-template?anant_inspection_type=%5B%22is%22%2C%22set%22%5D", __("Quality Inspection Template")],
			["/desk/service-level-agreement", __("Service Level Agreement")],
			["/desk/notification", __("Notification")],
		],
	},
];

const anant_standard_screens = (frm) => {
	const field = frm.get_field("standard_screens_html");
	if (!field) return;
	field.$wrapper.html(`<div class="row">${ANANT_STANDARD_SCREENS.map((g) => `<div class="col-md-4"><div class="form-section-heading uppercase">${anant_esc(g.group)}</div>
			${g.items.map(([href, title]) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title"><a href="${href}">${anant_esc(title)}</a></div></div></div>`).join("")}</div>`).join("")}</div>`);
};
