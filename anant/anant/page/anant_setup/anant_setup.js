// Anant Setup: home for administrators. Workflows, duties and roles, features, checks and companies.
anant.ui.register("anant-setup", __("Anant Setup"), (page) => {
	let tab = "workflows";
	page.set_primary_action(__("Run setup wizard"), () => frappe.set_route("anant-setup-wizard"), "es-line-arrow-up-right");
	const TABS = [
		["workflows", __("Workflows")],
		["duties", __("Duties and roles")],
		["features", __("Features")],
		["checks", __("Check templates")],
		["companies", __("Companies")],
		["existing", __("Existing tasks")],
		["v1", __("Import from v1")],
		["data", __("Sample data")],
	];

	const render = () =>
		anant.ui.load(page, "setup.state", {}, (s) => {
			const banner = s.needs_review.length
				? `<div class="anant-banner" role="status">${__("The workflow {0} was changed in ERPNext. Check its stage map.", [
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
			({ workflows, duties, features, checks, companies, existing, v1, data })[tab]($panel, s);
		});

	const workflows = ($p, s) => {
		const rows = s.workflows
			.map((w) => {
				const m = w.maps[0];
				return `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title">${anant.esc(w.name)} ${w.is_active ? `<span class="indicator-pill green">${__("In use")}</span>` : ""}
					${m ? `<span class="indicator-pill ${m.status === "Active" ? "blue" : m.status === "Needs review" ? "orange" : "gray"}">${__("Map")}: ${__(m.status)}</span>` : ""}</div>
					<div class="anant-item-meta">${w.name.startsWith("Anant ") ? __("Ready-made template") : __("Built in ERPNext")}</div>
					${w.broken.length ? `<div class="text-danger small">${__("{0} step(s) cannot run on this site, so saving tasks can fail.", [w.broken.length])}
						<details><summary>${__("Details")}</summary><ul>${w.broken.map((b) => `<li>${anant.esc(b)}</li>`).join("")}</ul></details></div>` : ""}</div>
					<div class="anant-item-actions">${w.broken.length ? `<button class="btn btn-xs btn-primary" data-copy="${anant.esc(w.name)}">${__("Make a working copy")}</button>` : ""}
					<button class="btn btn-xs btn-default" data-map="${anant.esc(w.name)}">${__("Map stages")}</button>
					<a class="btn btn-xs btn-default" href="/app/workflow/${encodeURIComponent(w.name)}">${__("Edit in ERPNext")}</a></div></div>`;
			})
			.join("");
		$p.html(anant.ui.section(__("Task workflows"), rows || anant.ui.empty(__("No task workflows yet.")),
			`<a class="btn btn-xs btn-default" href="/app/workflow/new?document_type=Task">${__("Create new workflow")}</a>`) +
			`<div class="anant-map-host"></div>`);
		$p.find("[data-copy]").on("click", function () {
			const wf = $(this).data("copy");
			frappe.confirm(__("Make an inactive copy of {0} without the steps that cannot run here? The original is not changed.", [wf]),
				() => anant.call("setup.make_working_copy", { workflow: wf }, this).then((name) => {
					frappe.show_alert({ message: __("Created {0}. Map its stages and press 'Use this workflow'.", [name]), indicator: "green" }, 8);
					render();
				}));
		});
				$p.find("[data-map]").on("click", function () {
			const wf = $(this).data("map");
			const $host = $p.find(".anant-map-host").html(anant.ui.loading(3));
			anant.get("setup.workflow_preview", { workflow: wf }).then((pv) => {
				$host.html(anant.ui.section(__("Stages for {0}", [wf]), `<div class="anant-map"></div>`,
					`<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-save="0">${__("Save map")}</button>
					<button class="btn btn-xs btn-primary" data-save="1">${__("Use this workflow")}</button></div>`));
				const read = anant.setup.map_editor($host.find(".anant-map"), pv);
				$host.find("[data-save]").on("click", function () {
					const activate = $(this).data("save");
					const go = () => anant.call("setup.save_workflow_map", { workflow: wf, rows: read(), activate }, this).then((r) => {
						if (r.problems.length) return anant.setup.show_problems($host.find(".anant-problems"), r.problems);
						frappe.show_alert({ message: activate ? __("{0} is now the task workflow", [wf]) : __("Map saved"), indicator: "green" });
						frappe.boot.anant && (frappe.boot.anant.setup_complete = frappe.boot.anant.setup_complete);
						render();
					});
					if (activate && !pv.is_active) {
						frappe.confirm(__("Switch every task on this site to the workflow {0}? ERPNext allows one task workflow at a time, so the current one is switched off.", [wf]), go);
					} else go();
				});
			});
		});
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

	const checks = ($p, s) => {
		$p.html(anant.ui.section(__("Check templates"), s.templates.length ? s.templates.map((t) => `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title"><a href="/app/anant-check-template/${encodeURIComponent(t.name)}">${anant.esc(t.name)}</a></div>
			<div class="anant-item-meta">${__(t.check_type)} ${t.enabled ? "" : "· " + __("Switched off")}</div></div></div>`).join("")
			: anant.ui.empty(__("No check templates yet.")),
			`<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-sample>${__("Load samples")}</button>
			<a class="btn btn-xs btn-primary" href="/app/anant-check-template/new">${__("New template")}</a></div>`));
		$p.find("[data-sample]").on("click", function () {
			anant.call("setup.load_sample_templates", {}, this).then(render);
		});
	};

	const companies = ($p, s) => {
		const on = new Set(s.company_settings.filter((c) => c.enabled).map((c) => c.company));
		$p.html(anant.ui.section(__("Companies that use Anant"), s.companies.map((c) => `<div class="anant-item">
			<label class="anant-item-main"><input type="checkbox" data-c="${anant.esc(c.name)}" ${on.has(c.name) ? "checked" : ""}> ${anant.esc(c.name)}</label>
			<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="/app/anant-company-settings/${encodeURIComponent(c.name)}">${__("Approval steps")}</a></div></div>`).join("")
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

	const v1 = ($p, s) => {
		const r = s.v1.report;
		const intro = s.v1.found
			? `<p>${__("This site has records from Anant v1. Run a dry run first: it reads everything and writes nothing, then shows what would come in.")}</p>`
			: `<p class="text-muted">${__("No Anant v1 records were found on this site.")}</p>`;
		const rows = r && r.sections
			? `<div class="anant-table-wrap"><table class="table table-sm"><thead><tr><th>${__("Records")}</th><th>${__("Found in v1")}</th>
				<th>${r.dry_run ? __("Would come in") : __("Came in")}</th><th>${__("Already in")}</th><th>${__("Skipped")}</th><th>${__("Still open")}</th></tr></thead>
				<tbody>${Object.values(r.sections).map((x) => `<tr><td>${anant.esc(__(x.label))}</td><td>${x.found}</td><td>${x.new}</td>
				<td>${x.already}</td><td>${x.skipped}</td><td>${x.open}</td></tr>`).join("")}</tbody></table></div>`
			: "";
		const notes = r
			? [...(r.attention || []), ...Object.values(r.sections || {}).flatMap((x) => x.notes)]
			: [];
		const report = r
			? `<h6>${r.dry_run ? __("Last dry run") : __("Last import")}: ${anant.esc(frappe.datetime.str_to_user(r.finished || r.started))}</h6>
				${r.message ? `<p>${anant.esc(r.message)}</p>` : ""}${rows}
				${notes.length ? `<details><summary>${__("{0} things to look at", [notes.length])}</summary><ul>${notes.map((n) => `<li>${anant.esc(n)}</li>`).join("")}</ul></details>` : ""}`
			: "";
		const ready = r && r.dry_run;
		$p.html(anant.ui.section(__("Import from Anant v1"), intro + report,
			s.v1.found ? `<button class="btn btn-xs btn-default" data-dry>${__("Dry run")}</button>
				<button class="btn btn-xs btn-primary" data-run ${ready || (r && !r.dry_run) ? "" : "disabled"}>${__("Import")}</button>
				${r && !r.dry_run ? `<button class="btn btn-xs btn-default" data-lock>${__("Make v1 records read-only")}</button>` : ""}` : ""));
		const go = (dry_run, btn) => anant.call("setup.run_v1_import", { dry_run }, btn).then(() => {
			frappe.show_alert({ message: __("Running in the background. The report shows here when it is done."), indicator: "blue" });
			setTimeout(render, 5000);
		});
		$p.find("[data-dry]").on("click", function () { go(1, this); });
		$p.find("[data-run]").on("click", function () {
			frappe.confirm(__("Bring the v1 records into Anant now? v1 records are not changed."), () => go(0, this));
		});
		$p.find("[data-lock]").on("click", function () {
			frappe.confirm(__("Make the v1 records read-only? People can still open and report on them."),
				() => anant.call("setup.lock_v1_records", {}, this).then((r) => {
					frappe.show_alert({ message: __("{0} v1 record types are read-only now.", [r.length]), indicator: "green" });
				}));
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
