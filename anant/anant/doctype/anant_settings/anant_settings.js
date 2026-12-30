// Anant Settings: everything Anant is set up with, in one place.
// - Workflows: which Task workflow is in use, what each state means to Anant, and switching to
//   another one. Workflows themselves are built and edited in the Workflow builder.
// - Features and Companies: Anant's own switches, and each company's own settings.
// - Connections: the standard screens where the rest is set (permissions, templates, service levels).
frappe.ui.form.on("Anant Settings", {
	refresh(frm) {
		// only people who may set Anant up (their own permission, or covering for someone who has it)
		if (window.anant && anant.can && !anant.can("SETUP") && frappe.session.user !== "Administrator") {
			frappe.show_alert({ message: __("You do not have permission to access Anant Settings."), indicator: "orange" });
			frappe.set_route("anant");
			return;
		}
		anant_workflows(frm);
		anant_company_settings(frm);
		anant_standard_screens(frm);
		anant_connected_apps(frm);
		anant_task_reminders(frm);
	},
	after_save(frm) {
		// Show or hide the Review Queue and inspection screens in the sidebar straight away, without a reload.
		const boot = (frappe.boot.anant = frappe.boot.anant || { access: [], features: {} });
		boot.features = boot.features || {};
		for (const key of ["enable_reviews", "enable_quality_checks", "enable_safety_checks"]) boot.features[key] = !!frm.doc[key];
		if (window.anant && anant.ui && anant.ui.hide_switched_off) anant.ui.hide_switched_off();
	},
});

// ---------------------------------------------------------------- Task reminders

// The switches are the Enabled box of two standard Notifications, so nothing is kept twice. Their
// wording, recipients and conditions are changed in the Notification itself.
const ANANT_REMINDERS = {
	"Anant task due today": [__("Due Today"), __("Sent on the day an open task is due.")],
	"Anant task late": [__("Overdue"), __("Sent once, on the day after the due date, if the task is still open.")],
};
const anant_task_reminders = (frm) => {
	const field = frm.get_field("task_reminders_html");
	if (!field || !window.anant || !anant.call) return;
	const draw = (rows) => {
		field.$wrapper.html(`<div class="table-responsive"><table class="table table-sm">
			<thead><tr><th>${__("Reminder")}</th><th>${__("Status")}</th><th></th></tr></thead>
			<tbody>${rows.map((r) => {
				const [label, note] = ANANT_REMINDERS[r.name] || [r.name, ""];
				return `<tr><td>${anant_esc(label)}<div class="small text-muted">${anant_esc(note)}</div></td>
					<td><span class="indicator-pill ${r.enabled ? "green" : "gray"}">${r.enabled ? __("Enabled") : __("Disabled")}</span></td>
					<td class="text-right"><button type="button" class="btn btn-xs btn-default" data-reminder="${anant_esc(r.name)}" data-enabled="${r.enabled ? 0 : 1}">${
						r.enabled ? __("Disable") : __("Enable")}</button>
						${r.exists ? `<a class="btn btn-xs btn-link" href="/desk/notification/${encodeURIComponent(r.name)}">${__("Edit")}</a>` : ""}</td></tr>`;
			}).join("")}</tbody></table></div>`);
		field.$wrapper.find("[data-reminder]").on("click", function () {
			const $b = $(this);
			anant.call("settings.set_task_reminder", { name: $b.data("reminder"), enabled: $b.data("enabled") }, this).then(draw);
		});
	};
	anant.get("settings.task_reminders").then(draw);
};

// ---------------------------------------------------------------- Connected apps

// Each connected Techo app: installed or not, and whether both sides allow the link. A link runs
// only while the switch here and the app's own switch for Anant are both on.
const anant_connected_apps = (frm) => {
	const field = frm.get_field("connected_apps_html");
	if (!field || !window.anant || !anant.call) return;
	anant.get("settings.connected_apps").then((apps) => {
		const state = (a) => {
			if (!a.installed) return `<span class="indicator-pill gray">${__("Not Installed")}</span>`;
			if (a.linked) return `<span class="indicator-pill green">${__("Synchronised")}</span>`;
			if (!a.anant_on) return `<span class="indicator-pill orange">${__("Disabled in Anant")}</span>`;
			return `<span class="indicator-pill orange">${__("Disabled in {0}", [anant_esc(a.label)])}</span>`;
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
			<thead><tr><th>${__("Application")}</th><th>${__("Status")}</th><th>${__("Last Synchronisation")}</th></tr></thead>
			<tbody>${apps.map((a) => `<tr><td>${anant_esc(a.label)}</td><td>${state(a)}</td><td>${caught(a)}</td></tr>`).join("")}</tbody></table></div>
			<p class="text-muted small">${__("Applications installed or re-enabled later are synchronised automatically, and System Managers are notified of the records created. Sync Now synchronises both applications again in the background.")}</p>
			<button class="btn btn-xs btn-default" data-sync-now ${apps.some((a) => a.linked) ? "" : "disabled"}>${__("Sync Now")}</button>`);
		field.$wrapper.find("[data-sync-now]").on("click", function () {
			anant.call("settings.sync_connected_apps", {}, this).then((started) =>
				frappe.show_alert({ message: __("Synchronisation started with {0}.", [started.length ? started.join(", ") : __("no application")]), indicator: "green" })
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

const anant_problems_html = (problems) => `<div class="anant-banner" role="status"><strong>${__("Resolve the following in the Workflow Builder before enabling this workflow:")}</strong>
	<ul>${problems.map((p) => `<li>${anant_esc(p)}</li>`).join("")}</ul></div>`;

const anant_workflows_panel = ($p, s, render) => {
	const badge = (w) => {
		if (w.is_active) return `<span class="indicator-pill green">${__("Enabled")}</span>`;
		if (w.loaded) return `<span class="indicator-pill blue">${__("Loaded")}</span>`;
		return `<span class="indicator-pill gray">${__("Not Loaded")}</span>`;
	};
	const flags = (w) => `${w.unset ? `<span class="indicator-pill orange">${__("{0} states not configured", [w.unset])}</span>` : ""}
		${w.broken.length ? `<span class="indicator-pill red">${__("Incompatible")}</span>` : ""}`;
	// one line about the workflow: how many states, review levels and inspection steps it has
	const summary = (w) => {
		const st = w.states || [];
		const parts = [__("{0} states", [st.length])];
		const levels = st.filter((x) => x.open_review).length;
		if (levels) parts.push(levels === 1 ? __("1 review level") : __("{0} review levels", [levels]));
		const checks = st.filter((x) => x.checks_must_pass).length;
		if (checks) parts.push(checks === 1 ? __("1 inspection stage") : __("{0} inspection stages", [checks]));
		return parts.join(" · ");
	};
	// the states in the order work moves through them, with what each means and who acts
	const states_table = (w) => {
		const st = [...(w.states || [])].sort((a, b) => (a.flow_index ?? 0) - (b.flow_index ?? 0));
		return `<div class="anant-table-wrap"><table class="table table-sm anant-state-table">
			<thead><tr><th>${__("State")}</th><th>${__("Status Category")}</th><th>${__("Responsible Roles")}</th><th>${__("Next States")}</th></tr></thead>
			<tbody>${st.map((x) => `<tr class="${x.reachable === false ? "anant-row-faded" : ""}">
				<td><span class="indicator-pill ${anant_esc(x.color || "gray")}">${anant_esc(x.name)}</span>
					${x.reachable === false ? `<div class="small text-muted">${__("No incoming transition")}</div>` : ""}</td>
				<td>${x.meaning ? anant_esc(__(x.meaning)) + (w.loaded ? "" : ` <span class="text-muted small">(${__("suggested")})</span>`)
					: `<span class="text-warning">${__("Status Category not set")}</span>`}</td>
				<td>${(x.roles || []).length && !x.is_closed && !x.is_cancelled ? anant.ui.role_badges(x.roles) : `<span class="text-muted">—</span>`}</td>
				<td class="small">${(x.leads_to || []).length ? x.leads_to.map((n) => anant_esc(n)).join(" · ") : `<span class="text-muted">—</span>`}</td>
			</tr>`).join("")}</tbody></table></div>`;
	};
	const builder = (name) => `/desk/workflow/${encodeURIComponent(name)}`;
	const source = (w) => (w.is_template ? __("Standard template") : __("Created in the Workflow Builder"));
	const broken_note = (w) => w.broken.length
		? `<div class="text-danger small">${__("{0} transition(s) cannot be executed on this site. Saving tasks may fail.", [w.broken.length])}
			<details><summary>${__("Details")}</summary><ul>${w.broken.map((b) => `<li>${anant_esc(b)}</li>`).join("")}</ul></details></div>`
		: "";
	const copy_btn = (w) => (w.broken.length
		? `<button class="btn btn-xs btn-default" data-copy="${anant_esc(w.name)}">${__("Create Working Copy")}</button>` : "");

	const in_use = s.workflows.find((w) => w.is_active);
	const others = s.workflows.filter((w) => !w.is_active && !w.is_template);
	const templates = s.workflows.filter((w) => !w.is_active && w.is_template);

	const banner = s.needs_review.length
		? `<div class="anant-banner" role="status">${__("Workflow {0} has states without a Status Category, or transitions that cannot be executed on this site. Resolve them in the Workflow Builder.", [
			s.needs_review.map((w) => `<a href="${builder(w)}"><strong>${anant_esc(w)}</strong></a>`).join(", ")])}</div>`
		: "";

	const current = in_use
		? `<div class="anant-wf-current">
			<div class="anant-wf-head"><div class="anant-item-main">
				<div class="anant-item-title">${anant_esc(in_use.name)} ${badge(in_use)} ${flags(in_use)}</div>
				<div class="anant-item-meta">${source(in_use)} · ${summary(in_use)}</div></div>
				<div class="anant-item-actions">${copy_btn(in_use)}
					<a class="btn btn-xs btn-default" href="${builder(in_use.name)}">${__("Edit in Workflow Builder")}</a></div></div>
			${broken_note(in_use)}
			<p class="text-muted small">${__("Status categories, review level names, manager notifications and mandatory reasons are configured on the workflow itself in the Workflow Builder (Status Category, Review Level Name, Notify Managers, Reason Required).")}</p>
			<details class="anant-wf-states"><summary>${__("View States ({0})", [(in_use.states || []).length])}</summary>${states_table(in_use)}</details>
		</div>`
		: anant.ui.empty(__("No task workflow is active. Enable a workflow below or start from a standard template. Until then, stages follow the task status."));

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
		: `<p class="text-muted">${__("No other task workflows are available. Create one in the Workflow Builder or start from a standard template.")}</p>`;
	const templates_html = templates.length
		? `<details class="anant-wf-templates"><summary>${__("Standard Templates ({0})", [templates.length])}</summary>
			<p class="text-muted small">${__("Templates supplied with Anant. To customise a template, open it in the Workflow Builder and duplicate it. The original remains unchanged.")}</p>
			${table(templates, (w) => `<a class="btn btn-xs btn-default" href="${builder(w.name)}">${__("Open to Duplicate")}</a>
				<button class="btn btn-xs btn-default" data-enable="${anant_esc(w.name)}">${__("Enable Without Changes")}</button>`)}
		</details>`
		: "";

	$p.html(banner
		+ anant.ui.section(__("Active Workflow"), current,
			`<a class="btn btn-xs btn-default" href="/desk/workflow/new?document_type=Task">${__("Create Workflow")}</a>`)
		+ anant.ui.section(__("Other Task Workflows"), others_html + templates_html));

	$p.off("click.anant");
	$p.on("click.anant", "a[href='#']", (e) => e.preventDefault());
	$p.on("click.anant", "[data-toggle-states]", function () {
		const $row = $p.find(`[data-states-for="${CSS.escape(String($(this).data("toggle-states")))}"]`);
		$row.attr("hidden", !$row.attr("hidden"));
	});
	const make_copy = (wf, btn) =>
		frappe.confirm(__("Create an inactive copy of {0} without the incompatible transitions? The original workflow is not modified.", [anant_esc(wf)]),
			() => anant.call("settings.make_working_copy", { workflow: wf }, btn).then((name) => {
				frappe.show_alert({ message: __("{0} created. Verify its status categories in the Workflow Builder, then select Enable.", [anant_esc(name)]), indicator: "green" }, 8);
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
				const d = new frappe.ui.Dialog({ title: __("{0} cannot be enabled", [wf]), fields: [{ fieldtype: "HTML", fieldname: "out" }],
					primary_action_label: broken.length ? __("Create Working Copy") : __("Close"),
					primary_action() { d.hide(); if (broken.length) make_copy(wf, $btn); } });
				d.get_field("out").$wrapper.html(anant_problems_html(pv.fatal));
				return d.show();
			}
			const fields = [{ fieldtype: "HTML", fieldname: "intro" }];
			pv.conflicts.forEach((c, i) => fields.push({
				fieldtype: "Select", fieldname: "map_" + i, reqd: 1, default: pv.default_state,
				label: __("Move {0} ({1} open tasks) to", [c.state, c.count]),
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
							frappe.show_alert({ message: __("{0} is now the active task workflow. {1} open tasks were moved.", [anant_esc(wf), r.migrated || 0]), indicator: "green" }, 8);
							render();
						});
				},
			});
			d.get_field("intro").$wrapper.html(`<p>${__("Only one task workflow can be active at a time. {0} will be disabled.", [anant_esc(pv.current_workflow || __("The current workflow"))])}</p>
				${pv.empty_count ? `<p>${__("{0} open tasks without a workflow state will be placed in {1}.", [pv.empty_count, anant_esc(pv.default_state || "")])}</p>` : ""}
				${pv.conflicts.length ? `<p><b>${__("Reassign open tasks")}</b>: ${__("the following states do not exist in {0}. Select the target state for each.", [anant_esc(wf)])}</p>` : ""}`);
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
				: `<tr class="text-muted"><td>${anant_esc(c.name)}</td><td colspan="4">${__("Not configured")}</td>
					<td><button class="btn btn-xs btn-default" data-new-company="${anant_esc(c.name)}">${__("Configure")}</button></td></tr>`;
		}).join("");
		field.$wrapper.html(companies.length
			? `<p class="text-muted">${__("Company-specific settings. Open a company to edit its settings.")}</p>
				<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr><th>${__("Company")}</th><th>${__("Anant Enabled")}</th><th>${__("Exit Approval Required")}</th>
				<th>${__("Blind Audit")}</th><th>${__("Dependency Enforcement")}</th><th></th></tr></thead>
				<tbody>${body}</tbody></table></div>`
			: `<p class="text-muted">${__("No companies found. Create a company first.")}</p>`);
		field.$wrapper.find("[data-new-company]").on("click", function () {
			frappe.new_doc("Anant Company Settings", { company: $(this).data("new-company"), enabled: 1 });
		});
	});
};

// ---------------------------------------------------------------- Connections

// Everything else Anant uses is set where it is set for the rest of the site.
const ANANT_STANDARD_SCREENS = [
	{
		group: __("Task Management"),
		items: [
			["/desk/workflow?document_type=Task", __("Workflow")],
			["/desk/task/view/kanban/Anant%20Stages", __("Stage Board")],
			["/desk/anant-rule", __("Anant Rules")],
		],
	},
	{
		group: __("Users and Permissions"),
		items: [
			["/desk/permission-manager/Anant%20Review%20Round", __("Role Permission Manager")],
			["/desk/role-profile", __("Role Profile")],
			["/desk/user", __("User")],
		],
	},
	{
		group: __("Inspections and Service Levels"),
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
