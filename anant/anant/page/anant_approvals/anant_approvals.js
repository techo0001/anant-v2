// Approvals: deadline extensions, task handovers, task exits and collaboration requests in one queue.
// Tabs by request type, one row per request with the change it asks for; Decide opens the full request.
anant.ui.register("anant-approvals", __("Approvals"), (page) => {
	const state = { tab: "all", filter: "", query: "", project: null, rows: [] };

	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { state.project = project.get_value() || null; draw(); },
	});

	const TABS = [
		{ key: "all", label: __("All"), test: () => true },
		{ key: "extension", label: __("Deadline Extension"), test: (r) => r.kind === "extension" },
		{ key: "handover", label: __("Task Handover"), test: (r) => r.kind === "handover" },
		{ key: "leave", label: __("Task Exit"), test: (r) => r.kind === "leave" },
		{ key: "help", label: __("Collaboration"), test: (r) => r.kind === "help" || r.kind === "help_info" },
	];

	// the number cards narrow the list to what they count
	const FILTERS = {
		mine: { label: __("Pending My Decision"), test: (r) => r.actionable },
		near: { label: __("SLA at Risk"), tone: "near", test: (r) => anant.ui.sla_state(r) === "near" },
		over: { label: __("SLA Breached"), tone: "late", test: (r) => anant.ui.sla_state(r) === "over" },
		others: { label: __("With Other Users"), test: (r) => !r.actionable },
	};

	const visible = () =>
		state.rows.filter((r) => (!state.project || r.project === state.project) && anant.ui.matches(r, state.query));

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.approvals", {}, (rows) => {
			state.rows = rows || [];
			page.$body.html(`<div class="anant-approval-cards"></div>
				${anant.ui.panel("", anant.ui.search(__("Search task, project or user")))}`);
			page.$body.find("[data-anant-search]").val(state.query);
			page.$body.find("[data-anant-search]").on("input", frappe.utils.debounce(function () {
				state.query = $(this).val() || "";
				draw();
			}, 200));
			page.$body.off(".anant-appr");
			page.$body.on("click.anant-appr", ".anant-tab", function () {
				state.tab = $(this).data("tab");
				draw();
			});
			anant.ui.bind_cards(page.$body, (key) => {
				state.tab = "all";
				state.filter = key;
				draw();
			});
			page.$body.on("click.anant-appr", "[data-clear-filter]", () => {
				state.filter = "";
				draw();
			});
			page.$body.on("click.anant-appr", "[data-decide]", function (e) {
				e.preventDefault();
				const r = state.rows.find((x) => x.name === $(this).data("decide"));
				if (r) anant.dialogs.decide_request(r).then(render);
			});
			page.$body.on("click.anant-appr", "[data-open-task]", function (e) {
				e.preventDefault();
				frappe.set_route("Form", "Task", String($(this).data("open-task")));
			});
			page.$body.on("click.anant-appr", "[data-evidence]", function (e) {
				e.preventDefault();
				window.open($(this).data("evidence"), "_blank", "noopener");
			});
			// opened from a notification: show that request's tab and its decision dialog
			const want = anant.ui.take_params("open");
			if (want.open) {
				const r = state.rows.find((x) => x.name === want.open);
				const tab = r && TABS.find((t) => t.key !== "all" && t.test(r));
				if (tab) state.tab = tab.key;
				draw();
				if (r && r.actionable && anant.approval_kind(r).method) anant.dialogs.decide_request(r).then(render);
				else if (!r) frappe.msgprint(__("This request is no longer pending your decision. It may have been decided or withdrawn."));
				return;
			}
			draw();
		});

	const draw = () => {
		if (!page.$body.find(".anant-panel").length) return;
		const rows = visible();
		page.$body.find(".anant-approval-cards").html(anant.ui.cards(
			Object.entries(FILTERS).map(([key, f]) => {
				const value = rows.filter(f.test).length;
				return { key, label: f.label, value, tone: value ? f.tone : "" };
			})
		));
		const filter = FILTERS[state.filter];
		const listed = filter ? rows.filter(filter.test) : rows;
		page.$body.find(".anant-tabs").html(
			anant.ui.tab_buttons(TABS.map((t) => ({ key: t.key, label: t.label, count: listed.filter(t.test).length })), state.tab)
		);
		// the ones this person decides first, the longest pending on top
		const items = listed
			.filter((TABS.find((t) => t.key === state.tab) || TABS[0]).test)
			.sort((a, b) => Number(!!b.actionable) - Number(!!a.actionable) || String(a.creation).localeCompare(String(b.creation)));
		page.$body.find(".anant-panel-body").html(
			(filter ? anant.ui.filter_chip(filter.label) : "") +
				(items.length
					? anant.ui.scroll(table(items), true)
					: anant.ui.empty(filter || state.query || state.project ? __("No records match the current filters.") : __("No requests are pending.")))
		);
	};

	// what a request asks for: the change itself, and what it means for the schedule
	const detail = (r) => {
		const note = {
			help: __("Pending project manager approval"),
			help_info: __("Pending response from collaborator"),
		}[r.kind];
		const effect = anant.cascade_text(r.cascade);
		return `${anant.esc(anant.approval_detail(r))}${[note, effect]
			.filter(Boolean).map((x) => `<span class="anant-sub-line">${anant.esc(x)}</span>`).join("")}`;
	};

	const table = (rows) =>
		anant.ui.table(
			[
				{ label: __("Task"), cls: "anant-col-main-cell" },
				{ label: __("Request Type"), width: "15%" },
				{ label: __("Requested By"), width: "16%" },
				{ label: __("Details"), width: "23%" },
				{ label: __("Pending For"), width: "12%" },
				{ cls: "anant-col-actions", width: "13%" },
			],
			rows.map((r) => {
				const kind = anant.approval_kind(r);
				const url = anant.ui.safe_url(r.evidence);
				const decide = r.actionable && kind.method;
				const items = [];
				if (url) items.push({ label: __("View Evidence"), attrs: `data-evidence="${anant.esc(url)}"` });
				if (decide) items.push({ label: __("Open Task Form"), attrs: `data-open-task="${anant.esc(r.task)}"` });
				return {
					cells: [
						`${anant.ui.task_link(r.task, r.task_subject)}
						<div class="anant-row-sub">${[r.task, r.project].filter(Boolean).map((x) => anant.esc(x)).join(" · ")} ${anant.ui.acting(r)}</div>`,
						`<span class="indicator-pill ${kind.color} anant-pill">${anant.esc(kind.label)}</span>`,
						`${anant.ui.person(r.from_user, r.from_name)}`,
						detail(r),
						anant.ui.age_pill(r) || `<span class="text-muted">${anant.ui.ago(r.creation)}</span>`,
						anant.ui.row_actions(
							decide
								? `<button type="button" class="btn btn-xs btn-default" data-decide="${anant.esc(r.name)}">${__("Decide")}</button>`
								: `<button type="button" class="btn btn-xs btn-default" data-open-task="${anant.esc(r.task)}">${__("Open Task")}</button>`,
							items,
							r.task_subject || r.task
						),
					],
				};
			})
		);
	return render;
});
