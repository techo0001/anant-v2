// Anant Settings: everything Anant is set up with, in one form.
// - Workflows: which Task workflow is in use and how Anant reads it (built in the Workflow builder).
// - Features, Defaults and Other apps: fields on this form.
// - Companies: each company's own Anant settings (Anant Company Settings).
// - Connections: the standard screens where the rest is set (permissions, templates, service levels).
frappe.ui.form.on("Anant Settings", {
	refresh(frm) {
		anant_settings_workflows(frm);
		anant_company_settings(frm);
		anant_connections(frm);
		frm.page.add_menu_item(__("Load sample inspection templates"), () =>
			anant.call("setup.load_sample_templates", {}).then((made) =>
				frappe.show_alert({ message: __("{0} sample templates added", [(made || []).length]), indicator: "green" })
			)
		);
	},
});

// Advice from the flaw check: amber, never blocking.
const problems_html = (problems) => `<div class="anant-banner" role="status"><strong>${__("Fix these in the Workflow builder before using this workflow:")}</strong>
	<ul>${problems.map((p) => `<li>${anant.esc(p)}</li>`).join("")}</ul></div>`;
const show_flaws = ($el, flaws, fatal = []) => {
	const f = flaws || [];
	$el.html((fatal || []).length ? problems_html(fatal) : "").append(
		f.length
			? `<div class="anant-callout is-amber" role="status"><strong>${__("Advice (does not stop you using this workflow):")}</strong>
				<ul>${f.map((x) => `<li>${anant.esc(x)}</li>`).join("")}</ul></div>`
			: `<div class="text-muted small">${__("No flaws found.")}</div>`
	);
};

// ---------------------------------------------------------------- Workflows tab
const anant_settings_workflows = (frm) => {
	const field = frm.get_field("workflows_html");
	if (!field) return;
	const $p = field.$wrapper;
	const render = () => {
		$p.html(anant.ui.loading(3));
		anant.get("setup.state").then((s) => {
			frm.dashboard.clear_headline();
			if (s.needs_review.length) {
				frm.dashboard.set_headline_alert(__("The workflow {0} has states with no meaning in Anant. Set them in the Workflow builder.", [
					s.needs_review.map((w) => `<a href="/app/workflow/${encodeURIComponent(w)}"><strong>${anant.esc(w)}</strong></a>`).join(", ")]), "orange");
			}
			$p.off();
			render_workflows(frm, $p, s, render);
		});
	};
	render();
};

const render_workflows = (frm, $p, s, render) => {
	const badge = (w) => {
		if (w.is_active) return `<span class="indicator-pill green">${__("Enabled")}</span>`;
		if (w.loaded) return `<span class="indicator-pill blue">${__("Loaded")}</span>`;
		return `<span class="indicator-pill gray">${__("Not loaded")}</span>`;
	};
	const flags = (w) => {
		return `${w.unset ? `<span class="indicator-pill orange">${__("{0} states not set up", [w.unset])}</span>` : ""}
			${w.flaw_count ? `<span class="indicator-pill orange">${__("{0} advice", [w.flaw_count])}</span>` : ""}
			${w.broken.length ? `<span class="indicator-pill red">${__("Cannot run here")}</span>` : ""}`;
	};
	// one line about the workflow: how many states, review levels and checks steps it has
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
				<td><span class="indicator-pill ${anant.esc(x.color || "gray")}">${anant.esc(x.name)}</span>
					${x.reachable === false ? `<div class="small text-muted">${__("No step leads here")}</div>` : ""}</td>
				<td>${x.meaning ? anant.esc(__(x.meaning)) + (w.loaded ? "" : ` <span class="text-muted small">(${__("suggested")})</span>`)
					: `<span class="text-warning">${__("Not set: Meaning in Anant")}</span>`}</td>
				<td>${(x.roles || []).length && !x.is_closed && !x.is_cancelled ? anant.ui.role_badges(x.roles) : `<span class="text-muted">—</span>`}</td>
				<td class="small">${(x.leads_to || []).length ? (x.leads_to || []).map((n) => anant.esc(n)).join(" · ") : `<span class="text-muted">—</span>`}</td>
			</tr>`).join("")}</tbody></table></div>`;
	};
	const source = (w) => (w.is_template ? __("Ready-made template") : __("Built in the Workflow builder"));
	const broken_note = (w) => w.broken.length
		? `<div class="text-danger small">${__("{0} step(s) cannot run on this site, so saving tasks can fail.", [w.broken.length])}
			<details><summary>${__("Details")}</summary><ul>${w.broken.map((b) => `<li>${anant.esc(b)}</li>`).join("")}</ul></details></div>`
		: "";
	// the rarer actions go in a small menu, so each row has one clear button
	const more_menu = (w, extra = []) => {
		const n = anant.esc(w.name);
		const items = [
			...extra,
			`<li><a class="dropdown-item" href="#" data-flaws="${n}">${__("Check flaws")}</a></li>`,
			`<li><a class="dropdown-item" href="/app/workflow/${encodeURIComponent(w.name)}">${__("Edit in Workflow builder")}</a></li>`,
			...(w.broken.length ? [`<li><a class="dropdown-item" href="#" data-copy="${n}">${__("Make a working copy")}</a></li>`] : []),
		];
		return `<div class="dropdown anant-more"><button class="btn btn-xs btn-default" data-toggle="dropdown" data-bs-toggle="dropdown"
			aria-haspopup="true" aria-expanded="false" aria-label="${__("More for {0}", [n])}"><span aria-hidden="true">&#8943;</span></button>
			<ul class="dropdown-menu dropdown-menu-right dropdown-menu-end">${items.join("")}</ul></div>`;
	};

	const in_use = s.workflows.find((w) => w.is_active);
	const others = s.workflows.filter((w) => !w.is_active && !w.is_template);
	const templates = s.workflows.filter((w) => !w.is_active && w.is_template);

	const current = in_use
		? `<div class="anant-wf-current">
			<div class="anant-wf-head"><div class="anant-item-main">
				<div class="anant-item-title">${anant.esc(in_use.name)} ${badge(in_use)} ${flags(in_use)}</div>
				<div class="anant-item-meta">${source(in_use)} · ${summary(in_use)}</div></div>
				<div class="anant-item-actions">
					${in_use.broken.length ? `<button class="btn btn-xs btn-primary" data-copy="${anant.esc(in_use.name)}">${__("Make a working copy")}</button>` : ""}
					<button class="btn btn-xs btn-default" data-flaws="${anant.esc(in_use.name)}">${__("Check flaws")}</button>
					<a class="btn btn-xs ${in_use.broken.length ? "btn-default" : "btn-primary"}" href="/app/workflow/${encodeURIComponent(in_use.name)}">${__("Edit in Workflow builder")}</a></div></div>
			${broken_note(in_use)}
			<p class="text-muted small">${__("What each state means to Anant, the name of each review level, who is told and which steps ask for a reason are set on the workflow itself in the Workflow builder (Meaning in Anant, Review level name, Tell managers, Reason needed). Anant reads them from there.")}</p>
			<details class="anant-wf-states"><summary>${__("Show states ({0})", [(in_use.states || []).length])}</summary>${states_table(in_use)}</details>
		</div>`
		: anant.ui.empty(__("No task workflow is in use yet. Enable one below, or use a ready-made template."));

	const table_rows = (list) => list.map((w) => `<tr data-wf-row="${anant.esc(w.name)}">
			<td><a href="#" data-toggle-states="${anant.esc(w.name)}" class="anant-wf-name">${anant.esc(w.name)}</a>
				<div class="anant-item-meta">${summary(w)}</div>${broken_note(w)}</td>
			<td>${badge(w)} ${flags(w)}</td>
			<td class="small text-muted">${anant.ui.ago(w.modified)}</td>
			<td class="text-right"><div class="anant-row-actions">
				<button class="btn btn-xs btn-default" data-enable="${anant.esc(w.name)}">${__("Enable")}</button>${more_menu(w)}</div></td>
		</tr>
		<tr class="anant-wf-states-row" data-states-for="${anant.esc(w.name)}" hidden><td colspan="4">${states_table(w)}</td></tr>`).join("");
	const others_html = others.length
		? `${others.length > 6 ? `<input type="search" class="form-control input-sm anant-wf-search" data-wf-search placeholder="${__("Search workflows")}" aria-label="${__("Search workflows")}">` : ""}
			<div class="anant-table-wrap"><table class="table table-sm anant-wf-table">
			<thead><tr><th>${__("Workflow")}</th><th>${__("Status")}</th><th>${__("Changed")}</th><th></th></tr></thead>
			<tbody>${table_rows(others)}</tbody></table></div>`
		: `<p class="text-muted">${__("No other task workflows. Create one in the Workflow builder, or start from a ready-made template.")}</p>`;

	const templates_html = templates.length
		? `<details class="anant-wf-templates"><summary>${__("Ready-made templates ({0})", [templates.length])}</summary>
			<p class="text-muted small">${__("Starting points that come with Anant. To change one, open it in the Workflow builder and use Duplicate; the original stays as it is.")}</p>
			<div class="anant-table-wrap"><table class="table table-sm anant-wf-table"><tbody>${templates.map((w) => `<tr data-wf-row="${anant.esc(w.name)}">
				<td><a href="#" data-toggle-states="${anant.esc(w.name)}" class="anant-wf-name">${anant.esc(w.name)}</a>
					<div class="anant-item-meta">${summary(w)}</div></td>
				<td class="text-right"><div class="anant-row-actions">
					<a class="btn btn-xs btn-default" href="/app/workflow/${encodeURIComponent(w.name)}">${__("Open to duplicate")}</a>
					${more_menu(w, [`<li><a class="dropdown-item" href="#" data-enable="${anant.esc(w.name)}">${__("Enable as it is")}</a></li>`])}</div></td>
			</tr>
			<tr class="anant-wf-states-row" data-states-for="${anant.esc(w.name)}" hidden><td colspan="2">${states_table(w)}</td></tr>`).join("")}</tbody></table></div>
		</details>`
		: "";

	$p.html(
		anant.ui.section(__("Workflow in use"), current,
			`<a class="btn btn-xs btn-default" href="/app/workflow/new?document_type=Task">${__("Create new workflow")}</a>`) +
		anant.ui.section(__("Other task workflows"), others_html + templates_html)
	);
	// links in the menus that stand for an action must not change the page address
	$p.on("click", "a[href='#']", (e) => e.preventDefault());
	$p.find("[data-toggle-states]").on("click", function () {
		const name = String($(this).data("toggle-states"));
		const $row = $p.find(`[data-states-for="${CSS.escape(name)}"]`);
		$row.attr("hidden", !$row.attr("hidden"));
	});
	$p.find("[data-wf-search]").on("input", function () {
		const q = ($(this).val() || "").toLowerCase();
		$p.find(".anant-wf-table [data-wf-row]").each(function () {
			const hit = String($(this).data("wf-row")).toLowerCase().includes(q);
			$(this).toggle(hit);
			if (!hit) $(this).next("[data-states-for]").attr("hidden", true);
		});
	});
	const make_copy = (wf, btn) =>
		frappe.confirm(__("Make an inactive copy of {0} without the steps that cannot run here? The original is not changed.", [anant.esc(wf)]),
			() => anant.call("setup.make_working_copy", { workflow: wf }, btn).then((name) => {
				frappe.show_alert({ message: __("Created {0}. Check its meanings in the Workflow builder, then press Enable.", [anant.esc(name)]), indicator: "green" }, 8);
				render();
			}));
	$p.find("[data-copy]").on("click", function () { make_copy(String($(this).data("copy")), this); });
	$p.find("[data-flaws]").on("click", function () {
		const wf = String($(this).data("flaws"));
		anant.get("setup.check_workflow_flaws", { workflow: wf }).then((r) => {
			const d = new frappe.ui.Dialog({ title: __("Flaw check: {0}", [wf]), size: "large", fields: [{ fieldtype: "HTML", fieldname: "out" }] });
			show_flaws(d.get_field("out").$wrapper, r.flaws, r.fatal);
			d.show();
		});
	});
	// Enable: show what would happen first (problems, advice, open tasks in states the new
	// workflow does not have), let the administrator pick where those tasks go, then switch.
	$p.find("[data-enable]").on("click", function () {
		const wf = String($(this).data("enable"));
		const $btn = $(this);
		anant.get("setup.switch_preview", { workflow: wf }).then((pv) => {
			if (pv.fatal.length) {
				const broken = (s.workflows.find((w) => w.name === wf) || {}).broken || [];
				const d = new frappe.ui.Dialog({ title: __("{0} cannot be enabled yet", [wf]), fields: [{ fieldtype: "HTML", fieldname: "out" }],
					primary_action_label: broken.length ? __("Make a working copy") : __("Close"),
					primary_action() { d.hide(); if (broken.length) make_copy(wf, $btn); } });
				d.get_field("out").$wrapper.html(problems_html(pv.fatal));
				return d.show();
			}
			const fields = [{ fieldtype: "HTML", fieldname: "intro" }];
			pv.conflicts.forEach((c, i) => fields.push({
				fieldtype: "Select", fieldname: "map_" + i, reqd: 1, default: pv.default_state,
				label: __("{0} ({1} open tasks) moves to", [c.state, c.count]),
				options: pv.target_states.map((t) => ({ value: t, label: t })),
			}));
			fields.push({ fieldtype: "HTML", fieldname: "flaws" });
			const d = new frappe.ui.Dialog({
				title: __("Enable {0}", [wf]),
				size: "large",
				fields,
				primary_action_label: pv.flaws.length ? __("Enable anyway") : __("Enable"),
				primary_action(v) {
					const mapping = {};
					pv.conflicts.forEach((c, i) => (mapping[c.state] = v["map_" + i]));
					anant.call("setup.enable_workflow", { workflow: wf, state_mapping: JSON.stringify(mapping), skip_flaw_check: 0 }, d.get_primary_btn())
						.then((r) => {
							d.hide();
							frappe.show_alert({ message: __("{0} is now the task workflow. {1} open tasks moved.", [anant.esc(wf), r.migrated || 0]), indicator: "green" }, 8);
							render();
						});
				},
			});
			d.get_field("intro").$wrapper.html(`<p>${__("Only one task workflow runs at a time, so {0} is switched off.", [anant.esc(pv.current_workflow || __("the current one"))])}</p>
				${pv.empty_count ? `<p>${__("{0} open tasks have no state yet and start in {1}.", [pv.empty_count, anant.esc(pv.default_state || "")])}</p>` : ""}
				${pv.conflicts.length ? `<p><b>${__("Move open tasks")}</b>: ${__("these states are not in {0}. Pick where their tasks go.", [anant.esc(wf)])}</p>` : ""}`);
			if (pv.flaws.length) show_flaws(d.get_field("flaws").$wrapper, pv.flaws);
			d.show();
		});
	});
};


// ---------------------------------------------------------------- Companies tab
// Each company's own Anant settings. "Uses Anant" is switched here; the rest opens the company's form.
const anant_company_settings = (frm) => {
	const field = frm.get_field("company_settings_html");
	if (!field) return;
	const esc = anant.esc;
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
			const url = `/app/anant-company-settings/${encodeURIComponent(c.name)}`;
			const toggle = `<input type="checkbox" data-uses="${esc(c.name)}" ${s && Number(s.enabled) ? "checked" : ""}
				aria-label="${esc(__("{0} uses Anant", [c.name]))}">`;
			return s
				? `<tr><td><a href="${url}">${esc(c.name)}</a></td><td>${toggle}</td><td>${yes(s.handover_needs_approval)}</td>
					<td>${yes(s.hide_inspector_from_team)}</td><td>${yes(s.block_start_on_dependencies)}</td>
					<td><a class="btn btn-xs btn-default" href="${url}">${__("Open")}</a></td></tr>`
				: `<tr class="text-muted"><td>${esc(c.name)}</td><td>${toggle}</td><td colspan="3">${__("Not set up for Anant yet")}</td>
					<td><button class="btn btn-xs btn-default" data-new-company="${esc(c.name)}">${__("Set up")}</button></td></tr>`;
		}).join("");
		field.$wrapper.html(companies.length
			? `<p class="text-muted">${__("Tick the companies that use Anant. Open a company to change its own settings.")}</p>
				<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr><th>${__("Company")}</th><th>${__("Uses Anant")}</th><th>${__("Leaving needs approval")}</th>
				<th>${__("Blind audit")}</th><th>${__("Dependencies block start")}</th><th></th></tr></thead>
				<tbody>${body}</tbody></table></div>
				<p class="text-muted">${__("How long reviews, approvals and inspections may wait, and who is told when they run late, are set in {0} and {1}.", [
					`<a href="/desk/service-level-agreement?document_type=${encodeURIComponent("Anant Review Round")}">${__("Service Level Agreement")}</a>`,
					`<a href="/desk/notification">${__("Notification")}</a>`])}</p>`
			: `<p class="text-muted">${__("Create a company first.")}</p>`);
		field.$wrapper.find("[data-new-company]").on("click", function () {
			frappe.new_doc("Anant Company Settings", { company: $(this).data("new-company"), enabled: 1 });
		});
		field.$wrapper.find("[data-uses]").on("change", function () {
			const on = field.$wrapper.find("[data-uses]:checked").map(function () { return $(this).data("uses"); }).get();
			anant.call("setup.save_companies", { companies: on }, this).then(() => {
				frappe.show_alert({ message: __("Saved"), indicator: "green" });
				anant_company_settings(frm);
			});
		});
	});
};

// ---------------------------------------------------------------- Connections tab
// The standard screens where the rest of Anant is set, drawn like a form's Connections.
const ANANT_CONNECTIONS = [
	{
		label: __("Workflows and permissions"),
		items: [
			{ doctype: "Workflow", filters: { document_type: "Task" }, new: { document_type: "Task" },
				help: __("Task workflows: their states, steps and who takes them, and what each state means to Anant.") },
			{ label: __("Role Permission Manager"), route: ["permission-manager", "Anant Review Round"],
				help: __("Who may do what in Anant: decide, review, inspect, assign, nominate, set up and view reports.") },
			{ doctype: "Role Profile", help: __("Sets of roles to give people, such as the Anant role profiles.") },
			{ doctype: "User", filters: { user_type: "System User" },
				help: __("People, their roles and, under User Permissions, the companies and projects they may see.") },
		],
	},
	{
		label: __("Inspections and service levels"),
		items: [
			{ doctype: "Quality Inspection Template", filters: { anant_inspection_type: ["is", "set"] },
				help: __("Inspection templates: the points to check, what passes, and the rules that plan them on tasks.") },
			{ doctype: "Service Level Agreement", help: __("How long reviews, approvals and inspections may wait, on which days and hours.") },
			{ doctype: "Notification", help: __("Who is told when something runs late, and the task reminders.") },
		],
	},
	{
		label: __("Anant"),
		items: [
			{ doctype: "Anant Company Settings", help: __("Each company's own Anant settings.") },
		],
	},
];

const anant_connections = (frm) => {
	const field = frm.get_field("connections_html");
	if (!field) return;
	const esc = anant.esc;
	const item_html = (it) => {
		const name = it.doctype || it.label;
		const label = it.doctype ? __(it.doctype) : it.label;
		const can_new = it.doctype && frappe.model.can_create(it.doctype);
		return `<div class="document-link" data-key="${esc(name)}" title="${esc(it.help || "")}">
			<div class="document-link-badge" data-key="${esc(name)}">
				${it.doctype ? `<span class="count hidden"></span>` : ""}
				<a class="badge-link" href="#" data-open="${esc(name)}">${esc(label)}</a>
			</div>
			${can_new ? `<button class="btn btn-new btn-secondary btn-xs icon-btn" data-new="${esc(name)}"
				title="${esc(__("New {0}", [label]))}">${frappe.utils.icon("add", "sm")}</button>` : ""}
		</div>`;
	};
	field.$wrapper.html(`<div class="form-dashboard-section form-links"><div class="section-body"><div class="transactions">
		<div class="row">${ANANT_CONNECTIONS.map((g) => `<div class="col-md-4">
			<div class="form-link-title">${esc(g.label)}</div>${g.items.map(item_html).join("")}</div>`).join("")}</div>
		</div></div></div>`);
	const all = ANANT_CONNECTIONS.flatMap((g) => g.items);
	const find = (key) => all.find((it) => (it.doctype || it.label) === key);
	field.$wrapper.find("[data-open]").on("click", function (e) {
		e.preventDefault();
		const it = find(String($(this).data("open")));
		if (it.route) return frappe.set_route(...it.route);
		frappe.route_options = Object.assign({}, it.filters || {});
		frappe.set_route("List", it.doctype);
	});
	field.$wrapper.find("[data-new]").on("click", function () {
		const it = find(String($(this).data("new")));
		frappe.new_doc(it.doctype, Object.assign({}, it.new || {}));
	});
	all.filter((it) => it.doctype).forEach((it) => {
		frappe.db.count(it.doctype, { filters: it.filters || {} }).then((n) => {
			field.$wrapper.find(`.document-link-badge[data-key="${CSS.escape(it.doctype)}"] .count`).text(n).removeClass("hidden");
		}).catch(() => {});
	});
};
