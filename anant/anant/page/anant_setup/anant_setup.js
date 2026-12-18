// Anant Setup: what only Anant knows (which workflow is in use and how Anant reads it, features,
// companies, existing tasks, sample data), with links to the standard screens for everything else:
// workflows are built in the Workflow builder, permissions in Role Permission Manager, inspection
// templates in Quality Inspection Template, service levels in Service Level Agreement.
anant.ui.register("anant-setup", __("Anant Setup"), (page) => {
	let tab = "workflows";
	const TABS = [
		["workflows", __("Workflows")],
		["features", __("Features")],
		["companies", __("Companies")],
		["existing", __("Existing tasks")],
		["data", __("Sample data")],
		["elsewhere", __("Set in standard screens")],
	];

	const render = () =>
		anant.ui.load(page, "setup.state", {}, (s) => {
			const banner = s.needs_review.length
				? `<div class="anant-banner" role="status">${__("The workflow {0} has states with no meaning in Anant. Set them in the Workflow builder.", [
						s.needs_review.map((w) => `<a href="/desk/workflow/${encodeURIComponent(w)}"><strong>${anant.esc(w)}</strong></a>`).join(", ")])}</div>`
				: "";
			const pending = s.existing_tasks.no_stage + s.existing_tasks.no_team;
			const tasks_note = pending && tab !== "existing"
				? `<div class="anant-banner" role="status">${__("Some tasks are not in Anant yet.")}
					<a href="#" data-goto-existing>${__("Bring them in")}</a></div>`
				: "";
			page.$body.html(`${banner}${tasks_note}
				<div class="anant-tabs" role="tablist">${TABS.map(([k, l]) =>
					`<button class="anant-tab ${k === tab ? "active" : ""}" role="tab" aria-selected="${k === tab}" data-tab="${k}">${l}</button>`).join("")}</div>
				<div class="anant-tab-panel" role="tabpanel"></div>`);
			page.$body.find("[data-goto-existing]").on("click", (e) => {
				e.preventDefault();
				tab = "existing";
				render();
			});
			page.$body.find(".anant-tab").on("click", function () {
				tab = $(this).data("tab");
				render();
			});
			const $panel = page.$body.find(".anant-tab-panel");
			({ workflows, features, companies, existing, data, elsewhere })[tab]($panel, s);
		});

	const workflows = ($p, s) => {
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
				`<li><a class="dropdown-item" href="/desk/workflow/${encodeURIComponent(w.name)}">${__("Edit in Workflow builder")}</a></li>`,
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
						<a class="btn btn-xs ${in_use.broken.length ? "btn-default" : "btn-primary"}" href="/desk/workflow/${encodeURIComponent(in_use.name)}">${__("Edit in Workflow builder")}</a></div></div>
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
						<a class="btn btn-xs btn-default" href="/desk/workflow/${encodeURIComponent(w.name)}">${__("Open to duplicate")}</a>
						${more_menu(w, [`<li><a class="dropdown-item" href="#" data-enable="${anant.esc(w.name)}">${__("Enable as it is")}</a></li>`])}</div></td>
				</tr>
				<tr class="anant-wf-states-row" data-states-for="${anant.esc(w.name)}" hidden><td colspan="2">${states_table(w)}</td></tr>`).join("")}</tbody></table></div>
			</details>`
			: "";

		$p.html(
			anant.ui.section(__("Workflow in use"), current,
				`<a class="btn btn-xs btn-default" href="/desk/workflow/new?document_type=Task">${__("Create new workflow")}</a>`) +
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
				anant.setup.show_flaws(d.get_field("out").$wrapper, r.flaws, r.fatal);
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
					d.get_field("out").$wrapper.html(anant.setup.problems_html(pv.fatal));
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
				if (pv.flaws.length) anant.setup.show_flaws(d.get_field("flaws").$wrapper, pv.flaws);
				d.show();
			});
		});
	};

	const features = ($p, s) => {
		$p.html(anant.ui.section(__("Features"), Object.entries(s.features)
			.map(([k, f]) => `<label class="anant-choice"><input type="checkbox" data-k="${k}" ${f.on ? "checked" : ""}>
				<span>${__(f.label)}</span></label>`).join(""),
			`<button class="btn btn-xs btn-primary" data-save>${__("Save")}</button>`));
		$p.find("[data-save]").on("click", function () {
			const out = {};
			$p.find("[data-k]").each(function () { out[$(this).data("k")] = this.checked ? 1 : 0; });
			anant.call("setup.save_features", { features: out }, this).then(() => frappe.show_alert({ message: __("Saved"), indicator: "green" }));
		});
	};

	const companies = ($p, s) => {
		const on = new Set(s.company_settings.filter((c) => c.enabled).map((c) => c.company));
		$p.html(anant.ui.section(__("Companies that use Anant"), s.companies.map((c) => `<div class="anant-item">
			<label class="anant-item-main"><input type="checkbox" data-c="${anant.esc(c.name)}" ${on.has(c.name) ? "checked" : ""}> ${anant.esc(c.name)}</label>
			<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="/desk/anant-company-settings/${encodeURIComponent(c.name)}">${__("Settings")}</a></div></div>`).join("")
			|| anant.ui.empty(__("Create a company first.")),
			`<button class="btn btn-xs btn-primary" data-save>${__("Save")}</button>`));
		$p.find("[data-save]").on("click", function () {
			const list = $p.find("[data-c]:checked").map(function () { return $(this).data("c"); }).get();
			anant.call("setup.save_companies", { companies: list }, this).then(render);
		});
	};

	const existing = ($p, s) => {
		const c = s.existing_tasks;
		const body = c.no_stage || c.no_team
			? `<p>${__("Anant lists tasks by stage and by task users. Tasks made before Anant was installed have neither yet.")}</p>
				<ul>${c.no_stage ? `<li>${__("{0} tasks have no stage", [c.no_stage])}</li>` : ""}
				${c.no_team ? `<li>${__("{0} tasks have people in Assigned To but no task users", [c.no_team])}</li>` : ""}</ul>
				<p class="text-muted">${__("Anant works out each stage from the task's workflow state or status, and makes the first assigned person the owner. Nothing else on the task changes.")}</p>`
			: `<p>${__("Every task is in Anant.")}</p>`;
		$p.html(anant.ui.section(__("Existing tasks"), body,
			`<button class="btn btn-xs btn-primary" data-bring>${__("Bring in existing tasks")}</button>`));
		$p.find("[data-bring]").on("click", function () {
			anant.call("setup.bring_in_tasks", {}, this).then(() => {
				frappe.show_alert({ message: __("Bringing tasks in. This runs in the background."), indicator: "blue" });
				setTimeout(render, 3000);
			});
		});
	};

	const data = ($p, s) => {
		$p.html(anant.ui.section(__("Sample data"), s.demo_project
			? `<p>${__("Sample project {0} is on this site.", [`<a href="/desk/project/${encodeURIComponent(s.demo_project)}">${anant.esc(s.demo_project)}</a>`])}</p>
				<button class="btn btn-sm btn-danger" data-del>${__("Delete sample data")}</button>`
			: `<p class="text-muted">${__("Create one sample project with a few tasks to try Anant. It can be deleted with one button.")}</p>
				<button class="btn btn-sm btn-default" data-make>${__("Try with sample data")}</button>`));
		$p.find("[data-make]").on("click", function () { anant.call("setup.create_demo", {}, this).then(render); });
		$p.find("[data-del]").on("click", function () {
			frappe.confirm(__("Delete the sample project and its tasks?"), () => anant.call("setup.delete_demo", {}, this).then(render));
		});
	};
	// Everything else is set where it is set for the rest of the site.
	const elsewhere = ($p, s) => {
		const link = (href, title, text) => `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title"><a href="${href}">${title}</a></div><div class="anant-item-meta">${text}</div></div>
			<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="${href}">${__("Open")}</a></div></div>`;
		$p.html(anant.ui.section(__("Set in standard screens"), [
			link("/desk/workflow?document_type=Task", __("Workflow"), __("Task workflows: their states, steps and who takes them, and what each state means to Anant.")),
			link("/desk/permission-manager/Anant%20Review%20Round", __("Role Permission Manager"),
				__("Who may do what in Anant: decide and review (Anant Review Round), inspect and manage (the inspections), work and assign users (Task), nominate (Anant Handover), set up Anant (Anant Settings) and view reports (Anant Activity).")),
			link("/desk/role-profile", __("Role Profile"), __("Sets of roles to give people, such as the Anant role profiles.")),
			link("/desk/user", __("User"), __("People, their roles and, under User Permissions, the companies and projects they may see.")),
			link("/desk/quality-inspection-template?anant_inspection_type=%5B%22is%22%2C%22set%22%5D", __("Quality Inspection Template"),
				__("Inspection templates: the points to check, what passes, and the rules that plan them on tasks. Mark a template Quality or Safety under Anant.")),
			link("/desk/service-level-agreement", __("Service Level Agreement"), __("How long reviews, approvals and inspections may wait, on which days and hours.")),
			link("/desk/notification", __("Notification"), __("Who is told when something runs late, and the task reminders.")),
		].join("") + `<div class="anant-item-actions" style="margin-top: var(--margin-sm)">
			<button class="btn btn-xs btn-default" data-sample>${__("Load sample inspection templates")}</button></div>`));
		$p.find("[data-sample]").on("click", function () {
			anant.call("setup.load_sample_templates", {}, this).then((made) =>
				frappe.show_alert({ message: __("{0} sample templates added", [(made || []).length]), indicator: "green" }));
		});
	};
	return render;
}, { needs: ["anant_setup.bundle.js"] });
