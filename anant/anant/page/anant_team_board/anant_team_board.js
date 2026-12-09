// Team Board: home for project managers.
anant.ui.register("anant-team-board", __("Team Board"), (page) => {
	const filters = { project: null, person: null };
	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { filters.project = project.get_value() || null; render(); },
	});
	const person = page.add_field({
		fieldtype: "Link", fieldname: "person", label: __("Person"), options: "User",
		change: () => { filters.person = person.get_value() || null; render(); },
	});
	page.set_primary_action(__("New task"), () => frappe.new_doc("Task", filters.project ? { project: filters.project } : {}), "add");
	page.add_inner_button(__("Open as Kanban"), () => frappe.set_route("List", "Task", "Kanban", "Anant Stages"));
	if (anant.feature("enable_collaboration")) {
		page.add_inner_button(__("Ask for help"), () => anant.dialogs.ask_for_help(null).then(() => render()));
	}

	const render = () =>
		anant.ui.load(page, "home.team_board", filters, (d) => {
			page.$body.html(`
				${anant.ui.cards([
					{ label: __("Open tasks"), value: d.counts.open },
					{ label: __("Late"), value: d.counts.overdue, tone: d.counts.overdue ? "late" : "" },
					{ label: __("In review"), value: d.counts.in_review },
					{ label: __("Waiting on you"), value: d.counts.waiting },
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main">${anant.ui.section(__("Team's tasks"), '<div class="anant-stage-tabs"></div>')}
					${anant.ui.section(__("Late work"), anant.ui.scroll(anant.ui.task_rows(d.overdue, { owner: true, actions: true, help: true, empty: __("Nothing is late.") })))}</div>
					<div class="anant-col-side">
						${anant.ui.section(__("Decisions waiting"), anant.ui.scroll(decisions(d.decisions, d.approvals)),
							`<a class="btn btn-xs btn-default" href="/app/anant-approvals">${__("All approvals")}</a>`)}
						${anant.ui.section(__("Workload"), anant.ui.scroll(workload(d.workload)))}
					</div>
				</div>`);
			anant.ui.stage_tabs(page.$body.find(".anant-stage-tabs"), d.by_stage, (rows) =>
				anant.ui.task_rows(rows, { owner: true, actions: true, help: true })
			);
			anant.ui.bind_task_actions(page.$body, () => render());
			page.$body.find("[data-decide]").on("click", function () {
				anant.dialogs.decide($(this).data("decide")).then(render);
			});
		});

	const decisions = (rounds, approvals) => {
		const items = rounds
			.map((r) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${__("Decide review: {0}", [anant.esc(r.task_subject)])}</div>
				<div class="anant-item-meta">${__("{0} recommended {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div></div>
				<div class="anant-item-actions"><button class="btn btn-xs btn-primary" data-decide="${r.name}">${__("Decide")}</button></div></div>`)
			.concat(
				approvals.filter((a) => a.actionable).slice(0, 5).map((a) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${anant.esc(kind_label(a))}</div>
				<div class="anant-item-meta">${anant.esc(a.from_name || "")} · ${anant.esc(a.task_subject || "")}</div></div>
				<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="/app/anant-approvals">${__("Open")}</a></div></div>`)
			);
		return items.length ? items.join("") : anant.ui.empty(__("Nothing is waiting for a decision."));
	};
	const kind_label = (a) =>
		({ extension: __("More time: {0} days", [a.extra_days || 0]), handover: __("Hand over"), leave: __("Leaving a task"),
			help: __("Help request to approve") })[a.kind] || a.kind;

	const workload = (rows) =>
		rows.length
			? `<div class="anant-rows">${rows
					.map((w) => `<div class="anant-row" style="grid-template-columns: minmax(0,1fr) auto auto">
					<div>${anant.ui.avatar(w.user)} ${anant.esc(w.name)}</div>
					<div class="anant-row-due">${__("{0} open", [w.open])}</div>
					<div class="anant-row-due ${w.overdue ? "is-late" : ""}">${w.overdue ? __("{0} late", [w.overdue]) : ""}</div></div>`)
					.join("")}</div>`
			: anant.ui.empty(__("No open work."));
	return render;
});
