// Pieces shared by Anant Setup and the Setup Wizard: the workflow state editor and the permissions editor.
frappe.provide("anant.setup");

anant.setup.FLAGS = [
	{ key: "checks_must_pass", label: __("Inspections must pass"), help: __("Planned inspections open here and must pass before the task is done.") },
	{ key: "is_rework", label: __("Rework / send back"), help: __("Work sent back for changes. Needs Amendment Remarks and counts as rework.") },
	{ key: "is_closed", label: __("Closed (done)"), help: __("The task is finished. Stops overdue counts.") },
	{ key: "is_cancelled", label: __("Cancelled"), help: __("Left out of open work and overdue counts.") },
	{ key: "start_timer", label: __("Start clock"), help: __("Sets the actual start date the first time a task gets here.") },
	{ key: "notify_manager", label: __("Tell managers"), help: __("Managers get a notification when a task gets here.") },
];

// The workflow's own states in workflow order, with the ERPNext roles that act in each (read live
// from the workflow's steps) and what each state means to Anant. Returns a function that reads the
// rows back; read.settings() gives the map's other settings.
anant.setup.map_editor = ($el, preview) => {
	const rows = preview.rows.map((r) => ({ ...r }));
	const settings = {
		flaw_check_enabled: preview.flaw_check_enabled == null ? 1 : Number(preview.flaw_check_enabled),
		grant_decide_duty_on_final: Number(preview.grant_decide_duty_on_final || 0),
		changes_actions: preview.changes_actions || "",
	};
	const review_value = (r) => (!r.open_review ? "" : r.final_level ? "final" : "review");
	const renumber = () => {
		// review levels follow the workflow order; exactly one final decision
		let n = 0;
		rows.forEach((r) => { r.review_level = r.open_review ? ++n : 0; });
		const review = rows.filter((r) => r.open_review);
		if (review.length && !review.some((r) => r.final_level)) review[review.length - 1].final_level = 1;
		rows.forEach((r) => { if (!r.open_review) r.final_level = 0; });
	};
	const actions = [...new Set((preview.transitions || []).map((t) => t.action))];
	const draw = () => {
		const multi = rows.filter((r) => r.open_review).length > 1;
		$el.html(`
			<p class="text-muted small">${__("You can also set these in ERPNext's Workflow builder: each state's \"Meaning in Anant\" and each step's \"Reason needed (Anant)\". Saving here writes them back to the workflow, so both always agree.")}</p>
			<div class="anant-table-wrap"><table class="table table-sm anant-map-table">
				<thead><tr><th>${__("Workflow state")}</th><th>${__("Who acts (from ERPNext)")}</th><th>${__("Review")}</th>
				${anant.setup.FLAGS.map((a) => `<th class="text-center" title="${anant.esc(a.help)}">${a.label}</th>`).join("")}</tr></thead>
				<tbody>${rows
					.map(
						(r, i) => `<tr data-i="${i}">
						<td><span class="indicator-pill ${anant.esc(r.color || "gray")}">${anant.esc(r.workflow_state)}</span></td>
						<td><div class="anant-state-roles">${(r.roles || []).length ? anant.ui.role_badges(r.roles) : `<span class="text-muted small">${__("No steps out")}</span>`}</div></td>
						<td><select class="form-control input-sm" data-f="review" aria-label="${__("Review at {0}", [anant.esc(r.workflow_state)])}">
							<option value="" ${review_value(r) === "" ? "selected" : ""}>${__("None")}</option>
							<option value="review" ${review_value(r) === "review" ? "selected" : ""}>${multi && r.open_review ? __("Review step (level {0})", [r.review_level]) : __("Review step")}</option>
							<option value="final" ${review_value(r) === "final" ? "selected" : ""}>${multi && r.open_review ? __("Final decision (level {0})", [r.review_level]) : __("Final decision")}</option>
						</select></td>
						${anant.setup.FLAGS.map(
							(a) => `<td class="text-center"><input type="checkbox" data-f="${a.key}" ${Number(r[a.key]) ? "checked" : ""}
								aria-label="${a.label}: ${anant.esc(r.workflow_state)}"></td>`
						).join("")}
					</tr>`
					)
					.join("")}</tbody></table></div>
			<label class="anant-choice"><input type="checkbox" data-s="flaw_check_enabled" ${settings.flaw_check_enabled ? "checked" : ""}>
				<span>${__("Check this workflow for flaws (optional)")}</span></label>
			<button class="btn btn-xs btn-default" data-run-flaws>${__("Run flaw check")}</button>
			<div class="anant-flaws"></div>
			<label class="anant-choice"><input type="checkbox" data-s="grant_decide_duty_on_final" ${settings.grant_decide_duty_on_final ? "checked" : ""}>
				<span>${__("Also give final-level roles Team Board & Approvals access")}</span></label>
			<p class="text-muted small">${__("Final approvers can already approve from the Review Queue without this. Leave it off for roles such as a client or director who should not manage team boards or requests.")}</p>
			<details><summary class="text-muted">${__("Steps in this workflow ({0})", [(preview.transitions || []).length])}</summary>
				<div class="anant-rows">${(preview.transitions || [])
					.map((t) => `<div class="anant-item-meta">${anant.esc(t.state)} → <strong>${anant.esc(t.action)}</strong> → ${anant.esc(t.next_state)} · <span class="anant-role-badge">${anant.esc(t.allowed)}</span>${
					t.reason ? ` · <span class="text-muted">${anant.esc(__(t.reason))}</span>` : ""}</div>`)
					.join("")}</div>
				<div class="anant-map-changes"><label><b>${__("Steps that ask for changes")}</b></label>
				<p class="text-muted small">${__("One action per line. These steps need a reason and count as asking for changes, whatever their name. This workflow's actions: {0}", [actions.map((a) => anant.esc(a)).join(", ")])}</p>
				<textarea class="form-control" rows="2" data-s="changes_actions" aria-label="${__("Steps that ask for changes")}">${anant.esc(settings.changes_actions)}</textarea></div>
			</details>
			<div class="anant-problems"></div>`);
		$el.find("[data-f]").on("change", function () {
			const i = $(this).closest("tr").data("i");
			const f = $(this).data("f");
			const r = rows[i];
			if (f === "review") {
				const v = $(this).val();
				r.open_review = v ? 1 : 0;
				if (v === "final") rows.forEach((x) => (x.final_level = x === r ? 1 : 0));
				else r.final_level = 0;
				if (v) ["is_closed", "is_cancelled", "is_rework", "checks_must_pass"].forEach((k) => (r[k] = 0));
				renumber();
				return draw();
			}
			r[f] = this.checked ? 1 : 0;
			// a state is one of closed, cancelled or rework at most
			if (this.checked && ["is_closed", "is_cancelled", "is_rework"].includes(f)) {
				["is_closed", "is_cancelled", "is_rework"].filter((k) => k !== f).forEach((k) => (r[k] = 0));
				r.open_review = 0;
				r.final_level = 0;
				renumber();
				draw();
			}
		});
		$el.find("[data-s]").on("change input", function () {
			const k = $(this).data("s");
			settings[k] = this.type === "checkbox" ? (this.checked ? 1 : 0) : $(this).val();
		});
		$el.find("[data-run-flaws]").on("click", function (e) {
			e.preventDefault();
			anant.get("setup.check_workflow_flaws", { workflow: preview.workflow, company: preview.company || null, rows: JSON.stringify(read()) })
				.then((r) => anant.setup.show_flaws($el.find(".anant-flaws"), r.flaws, r.fatal));
		});
		anant.setup.show_problems($el.find(".anant-problems"), preview.problems);
		if (settings.flaw_check_enabled && (preview.warnings || []).length) anant.setup.show_flaws($el.find(".anant-flaws"), preview.warnings);
	};
	const read = () => rows.map(({ stage, color, roles, __wf, ...r }) => ({ ...r, ...(__wf ? { __wf } : {}) }));
	read.settings = () => ({ ...settings });
	draw();
	return read;
};

// Permissions the review chain needs, proposed after a workflow map is saved. Nothing is given
// until the administrator agrees (saving a map or running migrate never widens permissions).
anant.setup.offer_access = (rows, done) => {
	if (!(rows || []).length) return done && done();
	const d = new frappe.ui.Dialog({
		title: __("Give these permissions?"),
		fields: [{ fieldtype: "HTML", fieldname: "list" }],
		primary_action_label: __("Give permissions"),
		primary_action() {
			anant.call("setup.give_access", { rows: JSON.stringify(rows) }, d.get_primary_btn()).then((added) => {
				d.hide();
				frappe.show_alert({ message: __("{0} permissions given", [(added || []).length]), indicator: "green" });
				done && done();
			});
		},
		secondary_action_label: __("Not now"),
		secondary_action() { d.hide(); done && done(); },
	});
	d.get_field("list").$wrapper.html(`<p>${__("The roles at this workflow's review levels need these permissions to see the Review Queue and act. They are role permissions like any other: change them later under Roles and permissions, or in Role Permission Manager.")}</p>
		<ul>${rows.map((r) => `<li>${anant.esc(r.label || r.access)}: <b>${anant.esc(r.role)}</b></li>`).join("")}</ul>`);
	d.show();
};

// Advice from the flaw check: amber, never blocking.
anant.setup.show_flaws = ($el, flaws, fatal = []) => {
	const f = flaws || [];
	$el.html(
		(fatal || []).length ? anant.setup.problems_html(fatal) : ""
	).append(
		f.length
			? `<div class="anant-callout is-amber" role="status"><strong>${__("Advice (does not stop you using this workflow):")}</strong>
				<ul>${f.map((x) => `<li>${anant.esc(x)}</li>`).join("")}</ul></div>`
			: `<div class="text-muted small">${__("No flaws found.")}</div>`
	);
};
anant.setup.problems_html = (problems) => `<div class="anant-banner" role="status"><strong>${__("Fix these before using this workflow:")}</strong>
	<ul>${problems.map((p) => `<li>${anant.esc(p)}</li>`).join("")}</ul></div>`;

anant.setup.show_problems = ($el, problems) => {
	$el.html(
		problems && problems.length
			? `<div class="anant-banner" role="status"><strong>${__("Fix these before using this workflow:")}</strong>
				<ul>${problems.map((p) => `<li>${anant.esc(p)}</li>`).join("")}</ul></div>`
			: `<div class="text-muted">${__("No problems found.")}</div>`
	);
};

// Roles and permissions: one multi-select of roles per Anant permission. Saving writes role
// permissions (the same rows Role Permission Manager shows). Returns a reader for
// [{access, roles}].
anant.setup.access_editor = ($el, state) => {
	const controls = {};
	$el.empty();
	$el.append(`<p class="text-muted">${__("Each line is a role permission on an Anant record. Pick the roles that have it; your own roles (for example Site Head) work the same way as the built-in ones. You can also change these in Role Permission Manager.")}</p>`);
	(state.access || []).forEach((row) => {
		const $row = $(`<div class="anant-access-row"></div>`).appendTo($el);
		controls[row.access] = frappe.ui.form.make_control({
			parent: $row,
			df: { fieldtype: "MultiSelectPills", fieldname: row.access, label: __(row.label),
				description: `<a href="/app/permission-manager/${encodeURIComponent(row.doctype)}">${__("{0} on {1}", [__(frappe.unscrub(row.ptype)), __(row.doctype)])}</a>`,
				get_data: (txt) => state.roles.filter((r) => !txt || r.toLowerCase().includes(txt.toLowerCase())).map((r) => ({ value: r, description: "" })) },
			render_input: true,
		});
		controls[row.access].set_value(row.roles || []);
	});
	return () => Object.entries(controls).map(([access, c]) => ({ access, roles: c.get_value() || [] }));
};
