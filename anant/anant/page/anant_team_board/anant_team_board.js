// Team Board: home for project managers.
anant.ui.register("anant-team-board", __("Team Board"), (page) => {
	const filters = { project: null, person: null };
	let open_limit = null; // open tasks to load; "Load More" raises it
	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { filters.project = project.get_value() || null; open_limit = null; render(); },
	});
	const person = page.add_field({
		fieldtype: "Link", fieldname: "person", label: __("Assigned User"), options: "User",
		change: () => { filters.person = person.get_value() || null; open_limit = null; render(); },
	});
	page.set_primary_action(__("New Task"), () => quick_create(), "add");
	page.add_menu_item(__("Kanban View"), () => frappe.set_route("List", "Task", "Kanban", "Anant Stages"));

	// Selected task names for the bulk bar. Kept across stage tabs and searches, cleared on reload.
	const selected = new Set();
	let states = [];
	const row_opts = (extra = {}) => ({ owner: true, actions: true, handover: true, select: true, selected, states, ...extra });

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "home.team_board", { ...filters, ...(open_limit ? { open_limit } : {}) }, (d) => {
			selected.clear();
			states = d.states || [];
			const pending = decisions(d.decisions, d.approvals);
			page.$body.html(`
				${anant.ui.delegation_banner(d.delegation)}
				${anant.ui.cards([
					{ key: "open", label: __("Open Tasks"), value: d.counts.open },
					{ key: "overdue", label: __("Overdue"), value: d.counts.overdue, tone: d.counts.overdue ? "late" : "" },
					{ key: "review", label: __("Under Review"), value: d.counts.in_review },
					{ key: "pending", label: __("Pending My Decision"), value: d.counts.waiting },
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main"><div class="anant-stage-tabs"></div></div>
					<div class="anant-col-side">
						${anant.ui.side(__("Pending Decisions"), d.counts.waiting, pending,
							`<a class="anant-head-link" href="/desk/anant-approvals">${__("View All")}</a>`)}
						${anant.ui.side(__("Workload"), 0, workload(d.workload))}
					</div>
				</div>`);
			anant.ui.more_note(page.$body.find(".anant-col-main"), d, (n) => { open_limit = n; render(); });
			const tabs = anant.ui.stage_tabs(page.$body.find(".anant-stage-tabs"), d.by_state || d.by_stage,
				(rows, { single }) => anant.ui.task_rows(rows, row_opts({ status: !single })),
				{ states: d.by_state ? states : null, all_active: true, page });
			// a number card shows the tasks it counts in the list
			const meta = (t) => states.find((m) => m.name === (t.display_state || t.workflow_state));
			const CARD = {
				open: [null, null],
				overdue: [__("Overdue"), (t) => t.overdue],
				review: [__("Under Review"), (t) => { const m = meta(t); return !!(m && (m.open_review || m.checks_must_pass)); }],
			};
			anant.ui.bind_cards(page.$body, (key) => {
				if (CARD[key]) tabs.show(anant.ui.ALL_ACTIVE, ...CARD[key]);
				else frappe.set_route("anant-approvals");
			});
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
			.map((r) => anant.ui.item(
				anant.ui.task_link(r.task, r.task_subject),
				`${__("Review")} · ${anant.esc(r.reviewer_name || "")}: ${__(r.recommendation)} ${anant.ui.acting(r)}`,
				`<button type="button" class="btn btn-xs btn-default" data-decide="${anant.esc(r.name)}">${__("Decide")}</button>`,
				anant.ui.age_pill(r)
			))
			.concat(
				approvals.filter((a) => a.actionable).slice(0, 5).map((a) => anant.ui.item(
					anant.ui.task_link(a.task, a.task_subject),
					`${anant.esc(anant.approval_kind(a).label)} · ${anant.esc(a.from_name || "")} ${anant.ui.acting(a)}`,
					`<a class="btn btn-xs btn-default" href="/desk/anant-approvals?open=${encodeURIComponent(a.name)}">${__("Decide")}</a>`,
					anant.ui.age_pill(a)
				))
			);
		return items.length ? items.join("") : anant.ui.empty(__("No decisions are pending."));
	};

	// one line per person; the figures across all their projects are in the tooltip
	const workload = (rows) =>
		rows.length
			? rows
					.map((w) => `<div class="anant-item" title="${anant.esc(__("All projects: {0} open, {1} overdue, {2} active projects", [w.global_open, w.global_overdue, w.active_projects]))}">
					<div class="anant-item-main"><div class="anant-item-title">${anant.ui.person(w.user, w.name)}</div>
						<div class="anant-item-meta">${__("{0} open", [w.open])}${w.overdue ? ` · <span class="anant-late">${__("{0} overdue", [w.overdue])}</span>` : ""}</div></div>
					<div class="anant-item-actions">${anant.ui.load_pill(w.load_level)}</div></div>`)
					.join("")
			: anant.ui.empty(__("No open tasks."));

	// Floating bar for the selected tasks: assign an owner, add a check, or move them to a stage.
	const bulk_bar = () => {
		$(".anant-bulk-bar").remove();
		if (!selected.size || frappe.get_route_str() !== "anant-team-board") return;
		const $bar = $(`<div class="anant-bulk-bar" role="region" aria-label="${__("Bulk actions")}">
			<span class="anant-bulk-count">${selected.size === 1 ? __("1 task selected") : __("{0} tasks selected", [selected.size])}</span>
			<button class="btn btn-sm btn-default" data-bulk="owner">${__("Assign Task Owner")}</button>
			<button class="btn btn-sm btn-default" data-bulk="check">${__("Add Inspection")}</button>
			<button class="btn btn-sm btn-default" data-bulk="move">${__("Change Status")}</button>
			<button class="btn btn-sm btn-link" data-bulk="clear">${__("Clear Selection")}</button></div>`).appendTo(page.main);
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
					__("Assign Task Owner to {0} Tasks", [tasks.length]), __("Assign")
				);
			if (kind === "check")
				return anant.get("task.check_templates").then((templates) => {
					if (!templates.length) return frappe.msgprint(__("No inspection templates are available. Create a Quality Inspection Template and set its Anant inspection type to Quality or Safety."));
					frappe.prompt(
						[{ fieldtype: "Select", fieldname: "template", label: __("Inspection"), reqd: 1,
							options: templates.map((t) => ({ value: t.name, label: `${__(t.check_type)}: ${t.name}` })) }],
						(v) => anant.call("task.bulk_add_check", { tasks, template: v.template }).then(bulk_done),
						__("Add Inspection to {0} Tasks", [tasks.length]), __("Add")
					);
				});
			if (kind === "move") {
				// the workflow's own states; a rework state needs the reason
				const rework = states.filter((s) => s.is_rework).map((s) => s.name);
				const d = new frappe.ui.Dialog({
					title: __("Change Status of {0} Tasks", [tasks.length]),
					fields: [
						{ fieldtype: "Select", fieldname: "state", label: __("New Status"), reqd: 1,
							options: states.filter((s) => !s.is_cancelled).map((s) => ({ value: s.name, label: __(s.name) })) },
						{ fieldtype: "Small Text", fieldname: "notes", label: __("Reason"),
							depends_on: (doc) => rework.includes(doc.state), mandatory_depends_on: (doc) => rework.includes(doc.state),
							description: __("Recorded as Amendment Remarks on every task returned for amendment.") },
					],
					primary_action_label: __("Update"),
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
				title: __("{0} updated, {1} not updated", [ok.length, failed.length]),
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

	// Quick create: the fields a task needs to start, Task Owner included. "Open Full Form" opens the standard form.
	const quick_create = () => {
		const d = new frappe.ui.Dialog({
			title: __("New Task"),
			fields: [
				{ fieldtype: "Data", fieldname: "subject", label: __("Subject"), reqd: 1 },
				{ fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project", default: filters.project },
				{ fieldtype: "Link", fieldname: "owner", label: __("Task Owner"), options: "User", reqd: 1,
					get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "exp_end_date", label: __("Due Date") },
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
			secondary_action_label: __("Open Full Form"),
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
