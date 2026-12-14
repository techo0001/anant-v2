// Setup Wizard: eight steps from an empty site to a working Anant.
// Nothing on the site changes until Finish on the last step; then everything is applied in one call.
anant.ui.register("anant-setup-wizard", __("Anant Setup Wizard"), (page) => {
	const STEPS = [
		__("Welcome"), __("Companies"), __("Features"), __("Workflow"),
		__("Roles and permissions"), __("People"), __("Inspections"), __("Review and finish"),
	];
	let step = 0;
	let s = null; // setup state from the server
	const choice = {
		companies: [], features: {}, workflow: { name: null, rows: [], activate: 1 },
		access: null, people: [], limit_new_users: 0, load_sample_checks: 1, sample_data: 0,
	};
	let read_map = null;
	let read_access = null;
	let people_list = null;

	const render = () => {
		if (s) return draw();
		anant.ui.load(page, "setup.state", {}, (state) => {
			s = state;
			choice.companies = s.company_settings.filter((c) => c.enabled).map((c) => c.company);
			if (!choice.companies.length && s.companies.length === 1) choice.companies = [s.companies[0].name];
			Object.entries(s.features).forEach(([k, f]) => (choice.features[k] = f.on || !s.setup_complete ? 1 : 0));
			choice.access = (s.access || []).map((r) => ({ ...r, roles: (r.roles || []).slice() }));
			const active = s.workflows.find((w) => w.is_active);
			choice.workflow.name = active ? active.name : (s.workflows.find((w) => w.name === "Anant With Review") || {}).name;
			draw();
		});
	};

	const draw = () => {
		page.$body.html(`
			<nav class="anant-steps" aria-label="${__("Setup steps")}">${STEPS.map((l, i) =>
				`<button class="anant-step ${i === step ? "active" : i < step ? "done" : ""}" data-step="${i}"
					${i === step ? 'aria-current="step"' : ""}>${i + 1}. ${l}</button>`).join("")}</nav>
			<section class="anant-section"><div class="anant-section-head"><h3>${STEPS[step]}</h3>
				<span class="text-muted small">${__("Step {0} of {1}", [step + 1, STEPS.length])}</span></div>
				<div class="anant-section-body anant-wizard-body"></div>
				<div class="anant-section-body anant-wizard-foot">
					<button class="btn btn-default btn-sm" data-back ${step === 0 ? "disabled" : ""}>${__("Back")}</button>
					<div>${step > 0 && step < STEPS.length - 1 ? `<button class="btn btn-default btn-sm" data-skip>${__("Skip")}</button>` : ""}
					<button class="btn btn-primary btn-sm" data-next>${step === STEPS.length - 1 ? __("Finish") : __("Continue")}</button></div>
				</div></section>`);
		const $b = page.$body.find(".anant-wizard-body");
		[welcome, companies, features, workflow, access, people, checks, review][step]($b);
		page.$body.find("[data-step]").on("click", function () { collect(); step = $(this).data("step"); draw(); });
		page.$body.find("[data-back]").on("click", () => { collect(); step--; draw(); });
		page.$body.find("[data-skip]").on("click", () => { step++; draw(); });
		page.$body.find("[data-next]").on("click", function () {
			collect();
			if (step === STEPS.length - 1) return finish(this);
			step++;
			draw();
		});
	};

	const collect = () => {
		const $b = page.$body.find(".anant-wizard-body");
		if (step === 1) choice.companies = $b.find("[data-c]:checked").map(function () { return $(this).data("c"); }).get();
		if (step === 2) $b.find("[data-k]").each(function () { choice.features[$(this).data("k")] = this.checked ? 1 : 0; });
		if (step === 3 && read_map) {
			choice.workflow.rows = read_map();
			Object.assign(choice.workflow, read_map.settings());
		}
		if (step === 4 && read_access) {
			const picked = Object.fromEntries(read_access().map((r) => [r.access, r.roles]));
			choice.access = choice.access.map((r) => ({ ...r, roles: picked[r.access] || [] }));
		}
		if (step === 5 && people_list) {
			choice.people = $b.find("[data-user]").map(function () {
				const profile = $(this).val();
				return profile ? { user: $(this).data("user"), role_profile: profile } : null;
			}).get();
			choice.limit_new_users = $b.find("[data-limit-new]").prop("checked") ? 1 : 0;
		}
		if (step === 6) {
			choice.load_sample_checks = $b.find("[data-samples]").prop("checked") ? 1 : 0;
			choice.sample_data = $b.find("[data-demo]").prop("checked") ? 1 : 0;
		}
	};

	const welcome = ($b) => {
		const ok = s.erpnext_ready;
		$b.html(`<p>${__("Anant adds task users, reviews, quality and safety inspections, deadline extensions, hand overs and collaboration to ERPNext Projects. Tasks stay ERPNext tasks.")}</p>
			<p>${__("This wizard takes about five minutes. Every step can be skipped and changed later in Anant Setup. Nothing changes on the site until you press Finish.")}</p>
			<ul class="list-unstyled">
				<li>${ok.company ? "✓" : "✗"} ${__("At least one company")}</li>
				<li>${ok.projects ? "✓" : "✗"} ${__("ERPNext Projects module")}</li>
			</ul>${ok.company ? "" : `<div class="anant-banner is-red">${__("Create a company in ERPNext before you continue.")}</div>`}`);
	};

	const companies = ($b) => {
		$b.html(`<p class="text-muted">${__("Pick which companies use Anant.")}</p>` + s.companies.map((c) =>
			`<label class="anant-choice"><input type="checkbox" data-c="${anant.esc(c.name)}" ${choice.companies.includes(c.name) ? "checked" : ""}>
			<span>${anant.esc(c.name)}</span></label>`).join(""));
	};

	const features = ($b) => {
		$b.html(`<p class="text-muted">${__("Switch on the parts you need. Task users, My Work and the Team Board are always on.")}</p>` +
			Object.entries(s.features).map(([k, f]) => `<label class="anant-choice"><input type="checkbox" data-k="${k}" ${choice.features[k] ? "checked" : ""}>
			<span>${__(f.label)}</span></label>`).join("") +
			`<div class="anant-placeholder">${__("Performance points come later, from a separate design.")}</div>`);
	};

	const workflow = ($b) => {
		$b.html(`<p class="text-muted">${__("Choose the ERPNext workflow your tasks follow, then confirm what each of its states means: review, rework, closed or cancelled. Build your own in ERPNext's Workflow screen and it shows up here.")}</p>
			<select class="form-control input-sm" data-wf aria-label="${__("Workflow")}" style="max-width: 360px">
				${s.workflows.map((w) => `<option value="${anant.esc(w.name)}" ${w.name === choice.workflow.name ? "selected" : ""}>${anant.esc(w.name)}${w.is_active ? " (" + __("in use") + ")" : ""}</option>`).join("")}
			</select>
			<p class="small"><a href="/app/workflow/new?document_type=Task" target="_blank" rel="noopener">${__("Create new workflow")}</a></p>
			<div class="anant-map">${anant.ui.loading(3)}</div>
			<label class="anant-choice"><input type="checkbox" data-activate ${choice.workflow.activate ? "checked" : ""}>
			<span>${__("Use this workflow for all tasks when I press Finish")}</span></label>`);
		const load = () => {
			choice.workflow.name = $b.find("[data-wf]").val();
			if (!choice.workflow.name) return $b.find(".anant-map").html(anant.ui.empty(__("No task workflows yet.")));
			anant.get("setup.workflow_preview", { workflow: choice.workflow.name }).then((pv) => {
				if (choice.workflow.rows.length && choice.workflow.rows[0].__wf === pv.workflow) pv.rows = choice.workflow.rows;
				pv.rows.forEach((r) => (r.__wf = pv.workflow));
				read_map = anant.setup.map_editor($b.find(".anant-map"), pv);
			});
		};
		$b.find("[data-wf]").on("change", () => { choice.workflow.rows = []; load(); });
		$b.find("[data-activate]").on("change", function () { choice.workflow.activate = this.checked ? 1 : 0; });
		load();
	};

	const access = ($b) => {
		read_access = anant.setup.access_editor($b, { ...s, access: choice.access });
	};

	const people = ($b) => {
		$b.html(anant.ui.loading(3));
		const draw_people = (users) => {
			people_list = users;
			const picked = Object.fromEntries((choice.people || []).map((p) => [p.user, p.role_profile]));
			$b.html(`<p class="text-muted">${__("Give each person a role profile. Anant adds the roles and lets them see the companies you picked. People keep the roles they already have.")}</p>
				<div class="anant-rows">${users.map((u) => `<div class="anant-row anant-row-pick">
					<div>${anant.ui.avatar(u.name)} ${anant.esc(u.full_name || u.name)} <span class="text-muted small">${anant.esc(u.name)}${u.company_limited ? "" : " · " + __("sees every company today")}</span></div>
					<select class="form-control input-sm" data-user="${anant.esc(u.name)}" aria-label="${__("Role profile for {0}", [anant.esc(u.full_name || u.name)])}">
						<option value="">${__("No change")}</option>
						${s.role_profiles.map((p) => `<option value="${anant.esc(p)}" ${picked[u.name] === p ? "selected" : ""}>${anant.esc(p.replace("Anant ", ""))}</option>`).join("")}
					</select></div>`).join("") || anant.ui.empty(__("No other users yet. Add people in ERPNext first."))}</div>
				${users.some((u) => !u.company_limited) ? `<label class="anant-choice"><input type="checkbox" data-limit-new ${choice.limit_new_users ? "checked" : ""}>
					<span><strong>${__("Also limit people who see every company today")}</strong><br><span class="text-muted">${__("Their first company limit hides the other companies from them everywhere in ERPNext, not only in Anant. Leave this off to keep what they see now.")}</span></span></label>` : ""}`);
		};
		if (people_list) draw_people(people_list);
		else anant.get("setup.people").then(draw_people);
	};

	const checks = ($b) => {
		$b.html(`<label class="anant-choice"><input type="checkbox" data-samples ${choice.load_sample_checks ? "checked" : ""}>
			<span><strong>${__("Load sample inspection templates")}</strong><br><span class="text-muted">${__("Two quality and two safety templates you can edit or delete.")}</span></span></label>
			<label class="anant-choice"><input type="checkbox" data-demo ${choice.sample_data ? "checked" : ""}>
			<span><strong>${__("Try with sample data")}</strong><br><span class="text-muted">${__("One sample project with a few tasks. Delete it later with one button in Anant Setup.")}</span></span></label>`);
	};

	const review = ($b) => {
		const on = Object.entries(choice.features).filter(([, v]) => v).map(([k]) => __(s.features[k].label));
		const people_count = (choice.people || []).length;
		$b.html(`<p>${__("Pressing Finish makes these changes:")}</p><ul>
			<li>${__("Companies")}: ${choice.companies.map(anant.esc).join(", ") || __("none picked")}</li>
			<li>${__("Features on")}: ${on.join(", ") || __("none")}</li>
			<li>${__("Workflow")}: ${anant.esc(choice.workflow.name || __("none"))}${choice.workflow.activate ? " · " + __("used for all tasks") : ""}</li>
			<li>${__("Permissions")}: ${__("{0} role links", [(choice.access || []).reduce((n, r) => n + (r.roles || []).length, 0)])}</li>
			<li>${__("People")}: ${__("{0} people get a role profile", [people_count])}</li>
			<li>${__("Sample inspection templates")}: ${choice.load_sample_checks ? __("yes") : __("no")}</li>
			<li>${__("Sample data")}: ${choice.sample_data ? __("yes") : __("no")}</li></ul>
			<div class="anant-problems"></div>`);
	};

	// Someone who jumps straight to "Review and finish" never opened the Workflow step: load the
	// suggested stage map for the chosen workflow so Finish still maps and switches it on.
	const ensure_rows = () => {
		const wf = choice.workflow;
		if (!wf.name || (wf.rows.length && wf.rows[0].__wf === wf.name)) return Promise.resolve();
		return anant.get("setup.workflow_preview", { workflow: wf.name }).then((pv) => {
			wf.rows = (pv.rows || []).map((r) => ({ ...r, __wf: pv.workflow }));
		});
	};

	const finish = (btn) => ensure_rows().then(() => {
		const payload = { ...choice, workflow: { ...choice.workflow, rows: (choice.workflow.rows || []).map(({ __wf, ...r }) => r) } };
		if (!payload.workflow.rows.length) payload.workflow = null; // no workflow picked
		return anant.call("setup.apply_wizard", { payload }, btn).then((r) => {
			if (r.workflow_problems && r.workflow_problems.length) {
				anant.setup.show_problems(page.$body.find(".anant-problems"), r.workflow_problems);
				frappe.msgprint(__("Setup is saved, but the workflow was not switched on because of the problems listed. Fix them in Anant Setup."));
			} else {
				frappe.show_alert({ message: __("Anant is set up"), indicator: "green" });
				if ((r.not_limited || []).length)
					frappe.show_alert({ message: __("{0} people still see every company. Limit them in ERPNext User Permissions if they should not.", [r.not_limited.length]), indicator: "orange" }, 10);
				if ((r.workflow_flaws || []).length)
					frappe.show_alert({ message: __("The flaw check has {0} pieces of advice about your workflow. See Anant Setup > Workflows.", [r.workflow_flaws.length]), indicator: "orange" }, 10);
			}
			if (frappe.boot.anant) frappe.boot.anant.setup_complete = true;
			anant.setup.offer_access(r.access_proposed, () => frappe.set_route(r.home || "anant-setup"));
		});
	});
	return render;
}, { needs: ["anant_setup.bundle.js"] });
