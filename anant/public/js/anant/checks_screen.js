// Shared by the Quality Inspections and Safety Inspections screens. Each kind keeps its own records,
// permissions and words. Inspections in one list with tabs; stop work orders and corrective actions beside it.
frappe.provide("anant.checks");

anant.checks.screen = (page, kind) => {
	const safety = kind === "Safety";
	const doctype = safety ? "Anant Safety Inspection" : "Anant Quality Inspection";
	// project managers and the quality / safety manager see every open check by default;
	// inspectors see their own
	const manager = anant.can("DECIDE") || anant.can(safety ? "MANAGE_SAFETY" : "MANAGE_QUALITY");
	const can_stop = anant.can("SAFETY") || anant.can("MANAGE_SAFETY");
	// anyone with the permission carries out any open check on the projects they can see
	// a check always belongs to a task: pick the task and one of this kind's templates
	if (manager)
		page.set_primary_action(__("New Inspection"), () =>
			anant.get("task.check_templates").then((templates) => {
				const mine = templates.filter((t) => t.check_type === kind);
				if (!mine.length) return frappe.msgprint(__("No inspection templates are available. Create a Quality Inspection Template and set its Anant inspection type to Quality or Safety."));
				frappe.prompt(
					[
						{ fieldtype: "Link", fieldname: "task", label: __("Task"), options: "Task", reqd: 1 },
						{ fieldtype: "Select", fieldname: "template", label: __("Inspection"), reqd: 1,
							options: mine.map((t) => ({ value: t.name, label: t.name })) },
					],
					(v) => anant.call("task.add_check", v).then(render),
					safety ? __("New Safety Inspection") : __("New Quality Inspection"),
					__("Add")
				);
			}), "add");

	const view = { tab: "due", query: "" }; // stays while the page refreshes
	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.check_list", { kind }, (d) => {
			const how = d.templates
				? ""
				: `<div class="anant-banner" role="note">
					<p><b>${safety ? __("No safety inspection templates are configured.") : __("No quality inspection templates are configured.")}</b>
					${__("Create a template with its inspection points. A project manager can then add it to a task (Task form, Reviews and Inspections), or a template rule can add it automatically. The inspection opens when the task reaches a workflow step that requires inspections, and the inspector records the results here.")}</p>
					<button type="button" class="btn btn-default btn-sm" data-act="new-template">${__("Create Template")}</button>
				</div>`;
			const due = d.open.filter((c) => c.due_today || c.overdue);
			const overdue = due.filter((c) => c.overdue).length;
			const TABS = [
				{ key: "due", label: __("Due"), rows: due, draw: open_table, empty: __("No inspections are due today.") },
				{ key: "upcoming", label: __("Upcoming"), rows: d.open.filter((c) => !(c.due_today || c.overdue)), draw: open_table,
					empty: __("No upcoming inspections.") },
				...(manager ? [{ key: "planned", label: __("Planned"), rows: d.planned, draw: planned_table, empty: __("No planned inspections."),
					note: __("Planned inspections open automatically when the task reaches its inspection step.") }] : []),
				{ key: "results", label: __("Results"), rows: d.recent, draw: results_table, empty: __("No results recorded.") },
			];
			page.$body.html(`
				${how}
				${anant.ui.cards([
					{ key: "due", label: __("Due Today or Overdue"), value: due.length, tone: overdue ? "late" : "" },
					{ key: "upcoming", label: __("Upcoming"), value: d.open.length - due.length },
					...(manager ? [{ key: "planned", label: __("Planned"), value: d.planned.length }] : []),
					{ label: __("Open Corrective Actions"), value: d.actions.length },
					...(safety ? [{ label: __("Stop Work Orders"), value: d.stopped.length, tone: d.stopped.length ? "late" : "" }] : []),
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main">${anant.ui.panel("", anant.ui.search(__("Search inspection or task")))}</div>
					<div class="anant-col-side">
						${safety ? anant.ui.side(__("Stop Work Orders"), d.stopped.length, stopped(d.stopped)) : ""}
						${anant.ui.side(__("Open Corrective Actions"), d.actions.length, actions(d.actions))}
					</div>
				</div>`);
			const draw = () => {
				const match = (c) => anant.ui.matches({ ...c, name: `${c.name} ${c.template || ""}` }, view.query);
				if (!TABS.some((t) => t.key === view.tab)) view.tab = "due";
				const tab = TABS.find((t) => t.key === view.tab);
				const rows = tab.rows.filter(match);
				page.$body.find(".anant-tabs").html(
					anant.ui.tab_buttons(TABS.map((t) => ({ key: t.key, label: t.label, count: t.rows.filter(match).length })), view.tab)
				);
				page.$body.find(".anant-panel-body").html(
					rows.length
						? (tab.note ? `<p class="anant-panel-note">${tab.note}</p>` : "") + anant.ui.scroll(tab.draw(rows), true)
						: anant.ui.empty(view.query ? __("No records match the current filters.") : tab.empty)
				);
			};
			// the first tab with something in it, the first time the screen opens
			if (!view.seen) view.tab = (TABS.find((t) => t.rows.length) || TABS[0]).key;
			view.seen = true;
			draw();
			page.$body.off(".anant-checks");
			page.$body.find("[data-anant-search]").val(view.query);
			page.$body.on("input.anant-checks", "[data-anant-search]", frappe.utils.debounce(function () {
				view.query = $(this).val() || "";
				draw();
			}, 200));
			const show = (key) => {
				view.tab = key;
				draw();
			};
			page.$body.on("click.anant-checks", ".anant-tab", function () {
				show(String($(this).data("tab")));
			});
			anant.ui.bind_cards(page.$body, show);
			page.$body.on("click.anant-checks", "[data-act]", function (e) {
				e.preventDefault();
				const $b = $(this);
				const name = $b.data("name");
				const act = $b.data("act");
				if (act === "new-template") return frappe.new_doc("Quality Inspection Template", { anant_inspection_type: kind });
				if (act === "record") return anant.dialogs.record_check(doctype, name).then(render);
				if (act === "stop") return anant.dialogs.stop_work(name).then(render);
				if (act === "open")
					return anant.call("task.open_check_now", { doctype, name }, $b).then((r) => {
						frappe.show_alert({ message: __("Inspection opened. Authorised inspectors can now record results."), indicator: "green" }, 7);
						render();
					});
				if (act === "postpone") return anant.dialogs.postpone_check(doctype, name).then(render);
				if (act === "waive") return anant.dialogs.waive_check(doctype, name).then(render);
				if (act === "fixes") return anant.dialogs.fixes(name).then(render);
				if (act === "assign")
					return anant.get("task.inspector_options", { doctype, name }).then((opts) => {
						if (!opts.length) return frappe.msgprint(__("No user with the required permission has access to this project."));
						frappe.prompt(
							[
								{ fieldtype: "Select", fieldname: "inspector", label: __("Inspector"), reqd: 1,
									options: opts.map((o) => ({ value: o.user, label: o.name })) },
								{ fieldtype: "Date", fieldname: "due_date", label: __("Due Date") },
							],
							(v) => anant.call("task.assign_check", { doctype, name, ...v }).then(render),
							__("Assign Inspector"),
							__("Save")
						);
					});
				if (act === "print") return window.open(anant.ui.certificate_url({ doctype, name }), "_blank", "noopener");
				if (act === "quality-action") return frappe.set_route("Form", "Quality Action", name);
				if (act === "recheck") return anant.call("task.recheck", { doctype, name }, $b).then(render);
				if (act === "action")
					return anant.call("task.corrective_action", { doctype, name }, $b).then((r) => frappe.set_route("Form", "Quality Action", r.name));
			});
		});

	// ------------------------------------------------------------------ the lists

	// an action of a row, as a button or as an entry of the row's menu
	const attrs = (act, name) => `data-act="${act}" data-name="${anant.esc(name)}"`;
	const button = (label, act, name) => `<button type="button" class="btn btn-xs btn-default" ${attrs(act, name)}>${label}</button>`;
	const entry = (label, act, name, danger = false) => ({ label, attrs: attrs(act, name), danger });
	const TASK = { label: __("Task"), width: "30%" };
	const ACTIONS = { cls: "anant-col-actions", width: "24%" };
	const task_cell = (c) => `${anant.ui.task_link(c.task, c.task_subject)}${c.project ? `<div class="anant-row-sub">${anant.esc(c.project)}</div>` : ""}`;

	const open_table = (rows) =>
		anant.ui.table(
			[{ label: __("Inspection"), cls: "anant-col-main-cell" }, TASK, { label: __("Due Date"), width: "18%" }, ACTIONS],
			rows.map((c) => {
				const items = [];
				if (manager) items.push(entry(__("Assign Inspector"), "assign", c.name));
				if ((manager || c.can_record) && c.status === "Open") items.push(entry(__("Postpone"), "postpone", c.name));
				if (manager) items.push(entry(__("Waive"), "waive", c.name));
				if (safety && !c.stop_work && can_stop) items.push(entry(__("Issue Stop Work Order"), "stop", c.name, true));
				const badges = [
					c.recheck_of ? `<span class="indicator-pill orange anant-pill">${__("Re-inspection")}</span>` : "",
					c.stop_work ? `<span class="indicator-pill red anant-pill">${__("Work Stopped")}</span>` : "",
					c.status === "Postponed" ? `<span class="indicator-pill orange anant-pill">${c.postponed_until ? __("Postponed to {0}", [anant.ui.date(c.postponed_until)]) : __("Postponed")}</span>` : "",
				].filter(Boolean).join(" ");
				return {
					cells: [
						`<span class="anant-strong">${anant.esc(c.template)}</span>${badges ? `<div class="anant-row-badges">${badges}</div>` : ""}
						${c.on_own_task ? `<div class="anant-row-sub">${__("You are assigned to this task. Another inspector must record the results.")}</div>` : ""}`,
						task_cell(c),
						`${anant.ui.due(c.due_date, c.overdue)}${!c.overdue && anant.ui.sla_state(c) ? `<div>${anant.ui.age_pill(c)}</div>` : ""}`,
						anant.ui.row_actions(c.can_record ? button(__("Record Results"), "record", c.name) : "", items, c.template),
					],
				};
			})
		);

	const planned_table = (rows) =>
		anant.ui.table(
			[{ label: __("Inspection"), cls: "anant-col-main-cell" }, { ...TASK, width: "45%" }, ACTIONS],
			rows.map((c) => ({
				cells: [`<span class="anant-strong">${anant.esc(c.template)}</span>`, task_cell(c), anant.ui.row_actions(button(__("Open Now"), "open", c.name))],
			}))
		);

	// what follows a failed inspection: inspect again, and a corrective action
	const follow_up = (c) =>
		c.quality_action
			? entry(__("View Corrective Action"), "quality-action", c.quality_action)
			: entry(__("Raise Corrective Action"), "action", c.name);

	const results_table = (rows) =>
		anant.ui.table(
			[{ label: __("Inspection"), cls: "anant-col-main-cell" }, TASK, { label: __("Result"), width: "18%" }, ACTIONS],
			rows.map((c) => {
				const failed = c.status === "Failed" && !c.on_own_task;
				const items = [];
				if (failed) {
					items.push(follow_up(c));
					if (safety && !c.stop_work && can_stop) items.push(entry(__("Issue Stop Work Order"), "stop", c.name, true));
				}
				const print = entry(__("Print Certificate"), "print", c.name);
				const recheck = failed && !c.recheck_open;
				if (recheck) items.unshift(print);
				return {
					cells: [
						`<a class="anant-task-link" href="/desk/${frappe.router.slug(doctype)}/${encodeURIComponent(c.name)}">${anant.esc(c.template)}</a>`,
						task_cell(c),
						`<span class="indicator-pill ${c.status === "Failed" ? "red" : c.status === "Waived" ? "gray" : "green"} anant-pill">${__(c.status)}</span>
						<span class="anant-sub-line">${anant.ui.ago(c.checked_on)}${failed && c.recheck_open ? " · " + __("Re-inspection open") : ""}</span>`,
						anant.ui.row_actions(
							recheck ? button(__("Re-inspect"), "recheck", c.name) : button(__("Print Certificate"), "print", c.name),
							items,
							c.template
						),
					],
				};
			})
		);

	// a stopped inspection is recorded (open), or inspected again and corrected (failed); passing the
	// re-inspection lifts the stop work order
	const can_follow = can_stop || anant.can("DECIDE");
	const stopped = (rows) =>
		rows.length
			? rows
					.map((s) => {
						const pill = `<span class="indicator-pill ${s.status === "Failed" ? "red" : "orange"} anant-pill">${__(s.status || "")}</span>`;
						const items = [];
						let main = "";
						if (!s.on_own_task) {
							if (["Open", "Postponed"].includes(s.status) && can_stop) main = button(__("Record Results"), "record", s.name);
							if (s.status === "Failed" && can_follow) {
								if (!s.recheck_open) main = button(__("Re-inspect"), "recheck", s.name);
								items.push(follow_up(s));
							}
						}
						return anant.ui.item(
							anant.ui.task_link(s.task, s.task_subject),
							`${anant.esc(s.template || "")} · ${anant.ui.ago(s.stopped_on)}${s.recheck_open ? " · " + __("Re-inspection open") : ""} ${pill}`,
							main || items.length ? anant.ui.row_actions(main, items, s.template) : "",
							`${s.stop_work_reason ? `<div class="anant-quote">${anant.esc(s.stop_work_reason)}</div>` : ""}
							${s.on_own_task ? `<div class="anant-item-meta">${__("You are assigned to this task. Another user must follow up.")}</div>` : ""}`
						);
					})
					.join("")
			: anant.ui.empty(__("No stop work orders are in force."));

	const actions = (rows) =>
		rows.length
			? rows
					.map((a) => anant.ui.item(
						`<a href="/desk/quality-action/${encodeURIComponent(a.name)}">${anant.esc(a.name)}</a>`,
						[a.anant_task ? anant.ui.task_link(a.anant_task, a.anant_task) : "", anant.ui.date(a.date)].filter(Boolean).join(" · "),
						button(__("Update"), "fixes", a.name)
					))
					.join("")
			: anant.ui.empty(__("No open corrective actions."));
	return render;
};
