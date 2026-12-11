// Anant Setup: home for administrators. Workflows, duties and roles, features, checks and companies.
anant.ui.register("anant-setup", __("Anant Setup"), (page) => {
	let tab = "workflows";
	page.set_primary_action(__("Run setup wizard"), () => frappe.set_route("anant-setup-wizard"), "es-line-arrow-up-right");
	const TABS = [
		["workflows", __("Workflows")],
		["duties", __("Duties and roles")],
		["features", __("Features")],
		["checks", __("Inspection templates")],
		["companies", __("Companies")],
		["existing", __("Existing tasks")],
		["data", __("Sample data")],
	];

	const render = () =>
		anant.ui.load(page, "setup.state", {}, (s) => {
			const banner = s.needs_review.length
				? `<div class="anant-banner" role="status">${__("The workflow {0} was changed in ERPNext. Check its settings.", [
						s.needs_review.map((m) => `<strong>${anant.esc(m.workflow)}</strong>`).join(", ")])}</div>`
				: "";
			const setup_note = s.setup_complete ? "" : `<div class="anant-banner">${__("Setup is not finished yet.")}
				<a href="/app/anant-setup-wizard">${__("Open the setup wizard")}</a></div>`;
			const pending = s.existing_tasks.no_stage + s.existing_tasks.no_team;
			const tasks_note = pending && tab !== "existing"
				? `<div class="anant-banner" role="status">${__("Some ERPNext tasks are not in Anant yet.")}
					<a href="#" data-goto-existing>${__("Bring them in")}</a></div>`
				: "";
			page.$body.html(`${setup_note}${banner}${tasks_note}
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
			({ workflows, duties, features, checks, companies, existing, data })[tab]($panel, s);
		});

	const workflows = ($p, s) => {
		const badge = (w) => {
			if (w.is_active) return `<span class="indicator-pill green">${__("Enabled")}</span>`;
			if (w.loaded) return `<span class="indicator-pill blue">${__("Loaded")}</span>`;
			return `<span class="indicator-pill gray">${__("Not loaded")}</span>`;
		};
		const flags = (w) => {
			const m = w.maps[0];
			return `${m && m.status === "Needs review" ? `<span class="indicator-pill orange">${__("Changed in ERPNext")}</span>` : ""}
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
			const unset = w.loaded ? st.filter((x) => !x.meaning).length : 0;
			if (unset) parts.push(`<span class="text-warning">${__("{0} not set up", [unset])}</span>`);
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
						: `<span class="text-warning">${__("Not set up")}</span>`}</td>
					<td>${(x.roles || []).length && !x.is_closed && !x.is_cancelled ? anant.ui.role_badges(x.roles) : `<span class="text-muted">—</span>`}</td>
					<td class="small">${(x.leads_to || []).length ? (x.leads_to || []).map((n) => anant.esc(n)).join(" · ") : `<span class="text-muted">—</span>`}</td>
				</tr>`).join("")}</tbody></table></div>`;
		};
		const source = (w) => (w.is_template ? __("Ready-made template") : __("Built in ERPNext"));
		const broken_note = (w) => w.broken.length
			? `<div class="text-danger small">${__("{0} step(s) cannot run on this site, so saving tasks can fail.", [w.broken.length])}
				<details><summary>${__("Details")}</summary><ul>${w.broken.map((b) => `<li>${anant.esc(b)}</li>`).join("")}</ul></details></div>`
			: "";
		// the rarer actions go in a small menu, so each row has one clear button
		const more_menu = (w, extra = []) => {
			const n = anant.esc(w.name);
			const items = [
				...extra,
				`<li><a class="dropdown-item" href="#" data-map="${n}">${__("Configure")}</a></li>`,
				`<li><a class="dropdown-item" href="#" data-flaws="${n}">${__("Check flaws")}</a></li>`,
				`<li><a class="dropdown-item" href="/app/workflow/${encodeURIComponent(w.name)}">${__("Edit in ERPNext")}</a></li>`,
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
						<button class="btn btn-xs ${in_use.broken.length ? "btn-default" : "btn-primary"}" data-map="${anant.esc(in_use.name)}">${__("Configure")}</button>
						<button class="btn btn-xs btn-default" data-flaws="${anant.esc(in_use.name)}">${__("Check flaws")}</button>
						<a class="btn btn-xs btn-default" href="/app/workflow/${encodeURIComponent(in_use.name)}">${__("Edit in ERPNext")}</a></div></div>
				${broken_note(in_use)}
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
			: `<p class="text-muted">${__("No other task workflows. Create one in ERPNext, or start from a ready-made template.")}</p>`;

		const templates_html = templates.length
			? `<details class="anant-wf-templates"><summary>${__("Ready-made templates ({0})", [templates.length])}</summary>
				<p class="text-muted small">${__("Starting points that come with Anant. Make your own copy to change it in ERPNext; the original stays as it is.")}</p>
				<div class="anant-table-wrap"><table class="table table-sm anant-wf-table"><tbody>${templates.map((w) => `<tr data-wf-row="${anant.esc(w.name)}">
					<td><a href="#" data-toggle-states="${anant.esc(w.name)}" class="anant-wf-name">${anant.esc(w.name)}</a>
						<div class="anant-item-meta">${summary(w)}</div></td>
					<td class="text-right"><div class="anant-row-actions">
						<button class="btn btn-xs btn-default" data-use-template="${anant.esc(w.name)}">${__("Use this template")}</button>
						${more_menu(w, [`<li><a class="dropdown-item" href="#" data-enable="${anant.esc(w.name)}">${__("Enable as it is")}</a></li>`])}</div></td>
				</tr>
				<tr class="anant-wf-states-row" data-states-for="${anant.esc(w.name)}" hidden><td colspan="2">${states_table(w)}</td></tr>`).join("")}</tbody></table></div>
			</details>`
			: "";

		$p.html(
			anant.ui.section(__("Workflow in use"), current,
				`<a class="btn btn-xs btn-default" href="/app/workflow/new?document_type=Task">${__("Create new workflow")}</a>`) +
			anant.ui.section(__("Other task workflows"), others_html + templates_html) +
			`<div class="anant-map-host"></div>`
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
		$p.find("[data-use-template]").on("click", function () {
			const wf = String($(this).data("use-template"));
			frappe.prompt(
				[{ fieldtype: "Data", fieldname: "name", label: __("Name of your workflow"), reqd: 1, default: wf.replace(/^Anant /, "") + " " + __("(our copy)") }],
				(v) => anant.call("setup.copy_workflow", { workflow: wf, name: v.name }).then((name) => {
					frappe.show_alert({ message: __("Created {0}. Change it in ERPNext, then Configure and Enable it here.", [anant.esc(name)]), indicator: "green" }, 8);
					render();
				}),
				__("Use {0}", [wf]),
				__("Make my copy")
			);
		});
		const make_copy = (wf, btn) =>
			frappe.confirm(__("Make an inactive copy of {0} without the steps that cannot run here? The original is not changed.", [anant.esc(wf)]),
				() => anant.call("setup.make_working_copy", { workflow: wf }, btn).then((name) => {
					frappe.show_alert({ message: __("Created {0}. Configure it and press Enable.", [anant.esc(name)]), indicator: "green" }, 8);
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
								if ((r.duties_added || []).length)
									frappe.msgprint({ title: __("Duties given"), indicator: "blue", message: `<ul>${r.duties_added.map((x) => `<li>${anant.esc(x)}</li>`).join("")}</ul>` });
								render();
							});
					},
				});
				d.get_field("intro").$wrapper.html(`<p>${__("ERPNext runs one task workflow at a time, so {0} is switched off.", [anant.esc(pv.current_workflow || __("the current one"))])}</p>
					${pv.empty_count ? `<p>${__("{0} open tasks have no state yet and start in {1}.", [pv.empty_count, anant.esc(pv.default_state || "")])}</p>` : ""}
					${pv.conflicts.length ? `<p><b>${__("Move open tasks")}</b>: ${__("these states are not in {0}. Pick where their tasks go.", [anant.esc(wf)])}</p>` : ""}`);
				if (pv.flaws.length) anant.setup.show_flaws(d.get_field("flaws").$wrapper, pv.flaws);
				d.show();
			});
		});
		const open_map = (wf, company) => {
			const $host = $p.find(".anant-map-host").html(anant.ui.loading(3));
			anant.get("setup.workflow_preview", { workflow: wf, company: company || null }).then((pv) => {
				const companies = pv.companies || [];
				const picker = companies.length > 1
					? `<label class="anant-map-company">${__("Settings for")}
						<select class="form-control input-sm" data-company aria-label="${__("Company")}">
							<option value="">${__("All companies")}</option>
							${companies.map((c) => `<option value="${anant.esc(c)}" ${c === company ? "selected" : ""}>${anant.esc(c)}</option>`).join("")}
						</select></label>
						<p class="text-muted small">${__("ERPNext runs one task workflow at a time. Company settings give that workflow different review steps and inspections for one company; put company conditions on the workflow's steps for different paths.")}</p>`
					: "";
				$host.html(anant.ui.section(__("Workflow: {0}", [wf]), `${picker}<div class="anant-map"></div>`,
					`<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-save="0">${__("Save")}</button>
					${pv.is_active ? `<button class="btn btn-xs btn-primary" data-save="1">${__("Save and keep using")}</button>` : ""}</div>`));
				$host.find("[data-company]").on("change", function () { open_map(wf, $(this).val() || null); });
				const read = anant.setup.map_editor($host.find(".anant-map"), pv);
				$host[0].scrollIntoView({ block: "start" }); // the editor opens below the list of workflows
				$host.find("[data-save]").on("click", function () {
					const activate = $(this).data("save");
					const args = { workflow: wf, rows: read(), activate, company: company || null, ...read.settings() };
					anant.call("setup.save_workflow_map", args, this).then((r) => {
						if (r.problems.length) return anant.setup.show_problems($host.find(".anant-problems"), r.problems);
						frappe.show_alert({ message: __("Saved"), indicator: "green" });
						const notes = (r.duties_added || []).map((d) => __("Duty given: {0}", [anant.esc(d)]));
						if (notes.length)
							frappe.msgprint({ title: __("Check these"), indicator: "blue", message: `<ul>${notes.map((n) => `<li>${n}</li>`).join("")}</ul>` });
						if ((r.warnings || []).length && read.settings().flaw_check_enabled) anant.setup.show_flaws($host.find(".anant-flaws"), r.warnings);
						else render();
					});
				});
			});
		};
		$p.find("[data-map]").on("click", function () { open_map(String($(this).data("map")), null); });
	};

	const duties = ($p, s) => {
		$p.html(anant.ui.section(__("Duties and roles"), `<div class="anant-duties"></div>`,
			`<button class="btn btn-xs btn-primary" data-save>${__("Save")}</button>`));
		const read = anant.setup.duties_editor($p.find(".anant-duties"), s);
		$p.find("[data-save]").on("click", function () {
			anant.call("setup.save_duties", { duties: read() }, this).then(() => {
				frappe.show_alert({ message: __("Duties saved. People see the new screens after they reload."), indicator: "green" });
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

	let check_filter = "";
	const checks = ($p, s) => {
		const list = s.templates.filter((t) => !check_filter || t.check_type === check_filter);
		const type_btn = (v, l) => `<button class="btn btn-xs ${check_filter === v ? "btn-primary" : "btn-default"}" data-type="${v}">${l}</button>`;
		const rows = list.map((t) => `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title"><a href="/app/anant-inspection-template/${encodeURIComponent(t.name)}">${anant.esc(t.name)}</a>
			<span class="indicator-pill ${t.check_type === "Safety" ? "orange" : "blue"}">${__(t.check_type)}</span>
			${t.enabled ? "" : `<span class="indicator-pill gray">${__("Switched off")}</span>`}</div>
			<div class="anant-item-meta">${__("{0} points to inspect", [t.points])} · ${t.rules ? __("{0} rules pick it for tasks", [t.rules]) : __("Picked by hand")}
			${t.description ? " · " + anant.esc(t.description) : ""}</div></div>
			<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-toggle="${anant.esc(t.name)}" data-on="${t.enabled ? 0 : 1}">${t.enabled ? __("Switch off") : __("Switch on")}</button>
			<a class="btn btn-xs btn-default" href="/app/anant-inspection-template/${encodeURIComponent(t.name)}">${__("Edit")}</a></div></div>`).join("");
		$p.html(anant.ui.section(__("Inspection templates"),
			`<p class="text-muted">${__("A template is the list of points an inspector goes through. Rules pick templates for tasks by task type, project type or project.")}</p>
			<div class="anant-item-actions" style="margin-bottom: var(--margin-sm)">${type_btn("", __("All"))}${type_btn("Quality", __("Quality"))}${type_btn("Safety", __("Safety"))}</div>
			${rows || anant.ui.empty(__("No inspection templates yet."))}`,
			`<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-sample>${__("Load samples")}</button>
			<button class="btn btn-xs btn-primary" data-new>${__("New template")}</button></div>`));
		$p.find("[data-type]").on("click", function () {
			check_filter = $(this).data("type") || "";
			checks($p, s);
		});
		$p.find("[data-new]").on("click", () => frappe.new_doc("Anant Inspection Template", check_filter ? { check_type: check_filter } : {}));
		$p.find("[data-toggle]").on("click", function () {
			anant.call("setup.set_template_enabled", { name: $(this).data("toggle"), enabled: $(this).data("on") }, this).then(render);
		});
		$p.find("[data-sample]").on("click", function () {
			anant.call("setup.load_sample_templates", {}, this).then(render);
		});
	};

	const companies = ($p, s) => {
		const on = new Set(s.company_settings.filter((c) => c.enabled).map((c) => c.company));
		$p.html(anant.ui.section(__("Companies that use Anant"), s.companies.map((c) => `<div class="anant-item">
			<label class="anant-item-main"><input type="checkbox" data-c="${anant.esc(c.name)}" ${on.has(c.name) ? "checked" : ""}> ${anant.esc(c.name)}</label>
			<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="/app/anant-company-settings/${encodeURIComponent(c.name)}">${__("Settings")}</a></div></div>`).join("")
			|| anant.ui.empty(__("Create a company in ERPNext first.")),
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
			? `<p>${__("Sample project {0} is on this site.", [`<a href="/app/project/${encodeURIComponent(s.demo_project)}">${anant.esc(s.demo_project)}</a>`])}</p>
				<button class="btn btn-sm btn-danger" data-del>${__("Delete sample data")}</button>`
			: `<p class="text-muted">${__("Create one sample project with a few tasks to try Anant. It can be deleted with one button.")}</p>
				<button class="btn btn-sm btn-default" data-make>${__("Try with sample data")}</button>`));
		$p.find("[data-make]").on("click", function () { anant.call("setup.create_demo", {}, this).then(render); });
		$p.find("[data-del]").on("click", function () {
			frappe.confirm(__("Delete the sample project and its tasks?"), () => anant.call("setup.delete_demo", {}, this).then(render));
		});
	};
	return render;
});
