// Team Board: home for project managers.
anant.ui.register("anant-team-board", __("Team Board"), (page) => {
	const filters = { project: null, person: null };
	let open_limit = null; // open tasks to load; "Show more" raises it
	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { filters.project = project.get_value() || null; open_limit = null; render(); },
	});
	const person = page.add_field({
		fieldtype: "Link", fieldname: "person", label: __("Person"), options: "User",
		change: () => { filters.person = person.get_value() || null; open_limit = null; render(); },
	});
	page.set_primary_action(__("New task"), () => quick_create(), "add");
	page.add_inner_button(__("Open as Kanban"), () => frappe.set_route("List", "Task", "Kanban", "Anant Stages"));


	// Selected task names for the bulk bar. Kept across stage tabs and searches, cleared on reload.
	const selected = new Set();
	let states = [];
	const row_opts = (extra = {}) => ({ owner: true, actions: true, handover: true, select: true, selected, states, ...extra });

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "home.team_board", { ...filters, ...(open_limit ? { open_limit } : {}) }, (d) => {
			selected.clear();
			states = d.states || [];
			page.$body.html(`
				${anant.ui.delegation_banner(d.delegation)}
				${anant.ui.cards([
					{ label: __("Open tasks"), value: d.counts.open },
					{ label: __("Late"), value: d.counts.overdue, tone: d.counts.overdue ? "late" : "" },
					{ label: __("In review"), value: d.counts.in_review },
					{ label: __("Waiting on you"), value: d.counts.waiting },
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main">${anant.ui.section(__("Team's tasks"), '<div class="anant-stage-tabs"></div>')}
					${anant.ui.section(__("Late work"), anant.ui.scroll(anant.ui.task_rows(d.overdue, row_opts({ empty: __("Nothing is late.") }))))}</div>
					<div class="anant-col-side">
						${anant.ui.section(__("Decisions waiting"), anant.ui.scroll(decisions(d.decisions, d.approvals)),
							`<a class="btn btn-xs btn-default" href="/desk/anant-approvals">${__("All approvals")}</a>`)}
						${anant.ui.section(__("Workload"), anant.ui.scroll(workload(d.workload)))}
					</div>
				</div>`);
			anant.ui.more_note(page.$body.find(".anant-col-main"), d, (n) => { open_limit = n; render(); });
			anant.ui.stage_tabs(page.$body.find(".anant-stage-tabs"), d.by_state || d.by_stage, (rows) => anant.ui.task_rows(rows, row_opts()),
				{ states: d.by_state ? states : null });
			anant.ui.bind_task_actions(page.$body, () => render());
			anant.ui.bind_delegation(page.$body, render);
			page.$body.off("change.anant-board").on("change.anant-board", "[data-select-task]", function () {
				const name = String($(this).data("select-task"));
				if (this.checked) selected.add(name);
				else selected.delete(name);
				page.$body.find(`[data-select-task="${CSS.escape(name)}"]`).prop("checked", this.checked);
				bulk_bar();
			});
			bulk_bar();
			page.$body.find("[data-decide]").on("click", function () {
				anant.dialogs.decide($(this).data("decide")).then(render);
			});
		});

	const decisions = (rounds, approvals) => {
		const items = rounds
			.map((r) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${__("Decide review: {0}", [anant.ui.task_link(r.task, r.task_subject)])}</div>
				<div class="anant-item-meta">${__("{0} recommended {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}
				${anant.ui.age_pill(r)} ${anant.ui.acting(r)}</div></div>
				<div class="anant-item-actions"><button class="btn btn-xs btn-primary" data-decide="${anant.esc(r.name)}">${__("Decide")}</button></div></div>`)
			.concat(
				approvals.filter((a) => a.actionable).slice(0, 5).map((a) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${anant.esc(kind_label(a))}</div>
				<div class="anant-item-meta">${anant.esc(a.from_name || "")} · ${anant.esc(a.task_subject || "")}
				${anant.ui.age_pill(a)} ${anant.ui.acting(a)}</div></div>
				<div class="anant-item-actions"><a class="btn btn-xs btn-default" href="/desk/anant-approvals">${__("Open")}</a></div></div>`)
			);
		return items.length ? items.join("") : anant.ui.empty(__("Nothing is waiting for a decision."));
	};
	const kind_label = (a) =>
		({ extension: __("More time: {0} days", [a.extra_days || 0]), handover: __("Hand over"), leave: __("Leaving a task"),
			help: __("Collaboration request to approve") })[a.kind] || a.kind;

	const workload = (rows) =>
		rows.length
			? `<div class="anant-rows">${rows
					.map((w) => `<div class="anant-row anant-row-3">
					<div>${anant.ui.avatar(w.user)} ${anant.esc(w.name)} ${anant.ui.load_pill(w.load_level)}
						<div class="anant-item-meta">${__("All projects: {0} open, {1} late, {2} active projects", [w.global_open, w.global_overdue, w.active_projects])}</div></div>
					<div class="anant-row-due">${__("{0} open", [w.open])}</div>
					<div class="anant-row-due ${w.overdue ? "is-late" : ""}">${w.overdue ? __("{0} late", [w.overdue]) : ""}</div></div>`)
					.join("")}</div>`
			: anant.ui.empty(__("No open work."));

	// Floating bar for the selected tasks: assign an owner, add a check, or move them to a stage.
	const bulk_bar = () => {
		$(".anant-bulk-bar").remove();
		if (!selected.size || frappe.get_route_str() !== "anant-team-board") return;
		const $bar = $(`<div class="anant-bulk-bar" role="region" aria-label="${__("Bulk actions")}">
			<span class="anant-bulk-count">${selected.size === 1 ? __("1 task selected") : __("{0} tasks selected", [selected.size])}</span>
			<button class="btn btn-sm btn-default" data-bulk="owner">${__("Assign owner")}</button>
			<button class="btn btn-sm btn-default" data-bulk="check">${__("Add inspection")}</button>
			<button class="btn btn-sm btn-default" data-bulk="move">${__("Move to state")}</button>
			<button class="btn btn-sm btn-link" data-bulk="clear">${__("Clear")}</button></div>`).appendTo(page.main);
		$bar.on("click", "[data-bulk]", function () {
			const kind = $(this).data("bulk");
			const tasks = [...selected];
			if (kind === "clear") {
				selected.clear();
				page.$body.find("[data-select-task]").prop("checked", false);
				return bulk_bar();
			}
			if (kind === "owner")
				return frappe.prompt(
					[{ fieldtype: "Link", fieldname: "owner", label: __("New Task Owner"), options: "User", reqd: 1,
						get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) }],
					(v) => anant.call("task.bulk_assign_owner", { tasks, owner: v.owner }).then(bulk_done),
					__("Assign owner to {0} tasks", [tasks.length]), __("Assign")
				);
			if (kind === "check")
				return anant.get("task.check_templates").then((templates) => {
					if (!templates.length) return frappe.msgprint(__("There are no inspection templates you can add. Add one in Quality Inspection Template and mark it Quality or Safety under Anant."));
					frappe.prompt(
						[{ fieldtype: "Select", fieldname: "template", label: __("Inspection"), reqd: 1,
							options: templates.map((t) => ({ value: t.name, label: `${__(t.check_type)}: ${t.name}` })) }],
						(v) => anant.call("task.bulk_add_check", { tasks, template: v.template }).then(bulk_done),
						__("Add an inspection to {0} tasks", [tasks.length]), __("Add")
					);
				});
			if (kind === "move") {
				// the workflow's own states; a state ticked "Rework / send back" needs the reason
				const rework = states.filter((s) => s.is_rework).map((s) => s.name);
				const d = new frappe.ui.Dialog({
					title: __("Move {0} tasks", [tasks.length]),
					fields: [
						{ fieldtype: "Select", fieldname: "state", label: __("State"), reqd: 1,
							options: states.filter((s) => !s.is_cancelled).map((s) => ({ value: s.name, label: __(s.name) })) },
						{ fieldtype: "Small Text", fieldname: "notes", label: __("Reason"),
							depends_on: (doc) => rework.includes(doc.state), mandatory_depends_on: (doc) => rework.includes(doc.state),
							description: __("Written to the Amendment Remarks of every task sent back.") },
					],
					primary_action_label: __("Move"),
					primary_action(v) {
						anant.call("task.bulk_move", { tasks, state: v.state, notes: v.notes }, d.get_primary_btn()).then((r) => {
							d.hide();
							bulk_done(r);
						});
					},
				});
				d.show();
			}
		});
	};
	const bulk_done = (r) => {
		const ok = (r && r.succeeded) || [];
		const failed = (r && r.failed) || [];
		if (failed.length) {
			frappe.msgprint({
				title: __("{0} done, {1} not done", [ok.length, failed.length]),
				indicator: "orange",
				message: `<ul>${failed.map((f) => `<li><b>${anant.esc(f.task)}</b>: ${anant.esc(f.error)}</li>`).join("")}</ul>`,
			});
		} else {
			frappe.show_alert({ message: __("{0} tasks updated", [ok.length]), indicator: "green" });
		}
		render();
	};
	$(document).on("page-change", () => {
		if (frappe.get_route_str() !== "anant-team-board") $(".anant-bulk-bar").remove();
	});

	// Quick create: the fields a task needs to start, Task Owner included. "Full form" opens the standard form.
	const quick_create = () => {
		const d = new frappe.ui.Dialog({
			title: __("New task"),
			fields: [
				{ fieldtype: "Data", fieldname: "subject", label: __("Subject"), reqd: 1 },
				{ fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project", default: filters.project },
				{ fieldtype: "Link", fieldname: "owner", label: __("Task Owner"), options: "User", reqd: 1,
					get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "exp_end_date", label: __("Due") },
				{ fieldtype: "Select", fieldname: "priority", label: __("Priority"), options: ["Low", "Medium", "High", "Urgent"], default: "Medium" },
				{ fieldtype: "Section Break" },
				{ fieldtype: "Text Editor", fieldname: "description", label: __("Description") },
			],
			size: "large",
			primary_action_label: __("Create"),
			primary_action(v) {
				const doc = {
					doctype: "Task",
					subject: v.subject,
					project: v.project,
					exp_end_date: v.exp_end_date,
					priority: v.priority,
					description: v.description,
					anant_team: [{ user: v.owner, member_role: "Owner", share: 100 }],
				};
				const $b = d.get_primary_btn().prop("disabled", true);
				frappe.call({
					method: "frappe.client.insert",
					args: { doc },
					callback: (r) => {
						if (!r || !r.message) return;
						d.hide();
						frappe.show_alert({ message: __("Task {0} created", [r.message.name]), indicator: "green" });
						render();
					},
					always: () => $b.prop("disabled", false),
				});
			},
			secondary_action_label: __("Full form"),
			secondary_action() {
				const v = d.get_values(true) || {};
				d.hide();
				frappe.new_doc("Task", { subject: v.subject, project: v.project, exp_end_date: v.exp_end_date, priority: v.priority });
			},
		});
		d.show();
	};
	return render;
});
