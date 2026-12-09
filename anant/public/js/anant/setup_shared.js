// Pieces shared by Anant Setup and the Setup Wizard: the workflow stage map editor and the duties editor.
frappe.provide("anant.setup");

anant.setup.STAGE_KEYS = ["Not started", "In progress", "In review", "Changes needed", "Done", "Cancelled"];
anant.setup.ACTIONS = [
	{ key: "start_timer", label: __("Start the clock") },
	{ key: "open_review", label: __("Open a review round") },
	{ key: "checks_must_pass", label: __("Checks must pass") },
	{ key: "notify_manager", label: __("Tell the manager") },
];

// Draws the states table for a workflow preview. Returns a function that reads the rows back.
anant.setup.map_editor = ($el, preview) => {
	const rows = preview.rows.map((r) => ({ ...r }));
	const draw = () => {
		$el.html(`
			<div class="anant-table-wrap"><table class="table table-sm anant-map-table">
				<thead><tr><th>${__("Workflow state")}</th><th>${__("Anant stage")}</th>
				${anant.setup.ACTIONS.map((a) => `<th class="text-center">${a.label}</th>`).join("")}</tr></thead>
				<tbody>${rows
					.map(
						(r, i) => `<tr data-i="${i}">
						<td><strong>${anant.esc(r.workflow_state)}</strong></td>
						<td><select class="form-control input-sm" data-f="stage" aria-label="${__("Anant stage for {0}", [anant.esc(r.workflow_state)])}">
							${anant.setup.STAGE_KEYS.map((s) => `<option value="${s}" ${r.stage === s ? "selected" : ""}>${__(s)}</option>`).join("")}
						</select></td>
						${anant.setup.ACTIONS.map(
							(a) => `<td class="text-center"><input type="checkbox" data-f="${a.key}" ${r[a.key] ? "checked" : ""}
								aria-label="${a.label}: ${anant.esc(r.workflow_state)}"></td>`
						).join("")}
					</tr>`
					)
					.join("")}</tbody></table></div>
			<details><summary class="text-muted">${__("Steps in this workflow ({0})", [preview.transitions.length])}</summary>
				<div class="anant-rows">${preview.transitions
					.map((t) => `<div class="anant-item-meta">${anant.esc(t.state)} → <strong>${anant.esc(t.action)}</strong> → ${anant.esc(t.next_state)} · ${anant.esc(t.allowed)}</div>`)
					.join("")}</div></details>
			<div class="anant-problems"></div>`);
		$el.find("[data-f]").on("change", function () {
			const i = $(this).closest("tr").data("i");
			const f = $(this).data("f");
			rows[i][f] = this.type === "checkbox" ? (this.checked ? 1 : 0) : $(this).val();
		});
		anant.setup.show_problems($el.find(".anant-problems"), preview.problems);
	};
	draw();
	return () => rows;
};

anant.setup.show_problems = ($el, problems) => {
	$el.html(
		problems && problems.length
			? `<div class="anant-banner" role="status"><strong>${__("Fix these before using this workflow:")}</strong>
				<ul>${problems.map((p) => `<li>${anant.esc(p)}</li>`).join("")}</ul></div>`
			: `<div class="text-muted">${__("No problems found.")}</div>`
	);
};

// Duties editor: one multi-select of roles per duty. Returns a reader for [{duty, role}].
anant.setup.duties_editor = ($el, state) => {
	const by_duty = {};
	state.all_duties.forEach((d) => (by_duty[d] = []));
	state.duties.forEach((d) => by_duty[d.duty] && by_duty[d.duty].push(d.role));
	const controls = {};
	$el.empty();
	$el.append(`<p class="text-muted">${__("Anant checks duties, never role names. Pick which roles hold each duty. Your own roles (for example Site Head) work the same way as the built-in ones.")}</p>`);
	state.all_duties.forEach((duty) => {
		const $row = $(`<div class="anant-duty-row"></div>`).appendTo($el);
		controls[duty] = frappe.ui.form.make_control({
			parent: $row,
			df: { fieldtype: "MultiSelectPills", fieldname: frappe.scrub(duty), label: __(duty),
				get_data: (txt) => state.roles.filter((r) => !txt || r.toLowerCase().includes(txt.toLowerCase())).map((r) => ({ value: r, description: "" })) },
			render_input: true,
		});
		controls[duty].set_value(by_duty[duty]);
	});
	return () => {
		const out = [];
		Object.entries(controls).forEach(([duty, c]) => (c.get_value() || []).forEach((role) => out.push({ duty, role })));
		return out;
	};
};
