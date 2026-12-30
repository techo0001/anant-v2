// My Work: home for the people who do the work. Their tasks on the left; what needs their action, the
// tasks to start with and their own requests on the right.
anant.ui.register("anant-my-work", __("My Work"), (page) => {
	// waiting rows the person answers here (Accept or Decline)
	const ANSWERABLE = ["help", "handover", "delegation"];
	anant.ui.out_of_office_button(page, () => render());
	anant.ui.schedule_views(page);
	let open_limit = null;
	const render = () =>
		anant.ui.load(page, "home.my_work", open_limit ? { open_limit } : {}, (d) => {
			page.$body.html(`
				${anant.ui.delegation_banner(d.delegation)}
				${anant.ui.cards([
					{ key: "active", label: __("Active Tasks"), value: d.counts.open },
					{ key: "late", label: __("Overdue"), value: d.counts.overdue, tone: d.counts.overdue ? "late" : "" },
					{ key: "week", label: __("Due This Week"), value: d.counts.due_this_week },
					{ key: "review", label: __("Under Review"), value: d.counts.in_review },
					...(d.points_this_month == null ? [] : [{ label: __("Points This Month"), value: d.points_this_month }]),
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main"><div class="anant-stage-tabs"></div></div>
					<div class="anant-col-side">
						${anant.ui.side(__("Action Required"), d.waiting.length, waiting(d.waiting))}
						${(d.focus_today || []).length ? anant.ui.side(__("Priority Tasks"), 0, focus(d.focus_today), load(d.my_load)) : ""}
						${anant.ui.side(__("My Requests"), 0, mine(d.mine))}
					</div>
				</div>`);
			anant.ui.more_note(page.$body.find(".anant-col-main"), d, (n) => { open_limit = n; render(); });
			const tabs = anant.ui.stage_tabs(page.$body.find(".anant-stage-tabs"), d.by_state || d.by_stage, (rows, { single }) =>
				anant.ui.task_rows(rows, { share: true, actions: true, status: !single, states: d.by_state ? d.states : null }),
				{ states: d.by_state ? d.states : null, all_active: true, page }
			);
			// each number card shows the tasks it counts, in the All Active tab
			const meta = (t) => (d.states || []).find((m) => m.name === (t.display_state || t.workflow_state));
			const today = frappe.datetime.get_today();
			const week = frappe.datetime.add_days(today, 7);
			const CARD = {
				active: [null, null],
				late: [__("Overdue"), (t) => t.overdue],
				week: [__("Due This Week"), (t) => t.exp_end_date && t.exp_end_date >= today && t.exp_end_date <= week],
				review: [__("Under Review"), (t) => { const m = meta(t); return !!(m && (m.open_review || m.checks_must_pass)); }],
			};
			anant.ui.bind_cards(page.$body, (key) => {
				const [label, test] = CARD[key];
				tabs.show(anant.ui.ALL_ACTIVE, label, test);
			});
			anant.ui.bind_task_actions(page.$body, () => render());
			anant.ui.bind_delegation(page.$body, render);
			page.$body.find("[data-answer]").on("click", function () {
				const row = (d.waiting || []).find((w) => w.name === $(this).data("name"));
				if (row) answer(row);
			});
			page.$body.find("[data-open-drawer]").on("click", function () {
				anant.drawer.open(String($(this).data("open-drawer")), { on_change: anant.ui.refresh_current });
			});
			// opened from a notification: show that request's answer dialog straight away
			const want = anant.ui.take_params("answer", "name");
			if (want.name) {
				const row = (d.waiting || []).find((w) => w.name === want.name && ANSWERABLE.includes(w.kind));
				if (row) answer(row);
				else frappe.msgprint(__("This request is no longer pending your response. It may have been answered or withdrawn."));
			}
			page.$body.find("[data-withdraw]").on("click", function () {
				const $b = $(this);
				frappe.confirm(__("Withdraw this request?"), () =>
					anant.call("task.withdraw", { doctype: $b.data("withdraw"), name: $b.data("name") }, $b).then(render)
				);
			});
		});

	const answer = (row) => {
		if (row.kind === "delegation") {
			const intro = `<p>${anant.esc(__("{0} has nominated you as delegate while out of office ({1}). On acceptance, their reviews and approvals appear in your queues, marked with their name.", [row.from_name, row.note]))}</p>
				${row.reason ? `<div class="anant-quote">${anant.esc(row.reason)}</div>` : ""}
				<p class="text-muted small">${__("Remarks are mandatory when declining.")}</p>`;
			anant.dialogs.answer("task.answer_delegation", row.name, __("Act as Delegate for {0}", [anant.esc(row.from_name)]), __("Accept"), __("Decline"), intro).then(render);
			return;
		}
		const help = row.kind === "help";
		const method = help ? "task.answer_help" : "task.answer_handover";
		const title = help ? __("Collaboration Request") : __("Task Handover");
		const intro = help ? anant.dialogs.help_brief(row) : anant.dialogs.handover_brief(row);
		anant.dialogs.answer(method, row.name, title, __("Accept"), __("Decline"), intro).then(render);
	};

	const load = (l) => l
		? `<span title="${anant.esc(__("{0} open tasks in {1} active projects", [l.global_open, l.active_projects]))}">${anant.ui.load_pill(l.load_level)}</span>`
		: "";
	const focus = (rows) => rows
		.map((t) => anant.ui.item(
			anant.ui.task_link(t.name, t.subject),
			[t.project, ...(t.focus_reasons || [])]
				.filter(Boolean).map((x) => anant.esc(x)).join(" · ")
		))
		.join("");

	const waiting = (rows) => {
		if (!rows.length) return anant.ui.empty(__("No action is required."));
		return rows
			.map((r) => anant.ui.item(
				r.task && !ANSWERABLE.includes(r.kind) ? anant.ui.task_link(r.task, r.title) : anant.esc(r.title),
				[
					r.from_name ? __("From {0}", [anant.esc(r.from_name)]) : "",
					r.share_offered ? __("{0}% share offered", [r.share_offered]) : "",
					r.by_name ? (r.level_label ? __("Requested by {0} ({1})", [anant.esc(r.by_name), anant.esc(r.level_label)]) : __("Requested by {0}", [anant.esc(r.by_name)])) : "",
				].filter(Boolean).join(" · "),
				ANSWERABLE.includes(r.kind)
					? `<button type="button" class="btn btn-xs btn-default" data-answer="${anant.esc(r.kind)}" data-name="${anant.esc(r.name)}">${__("Respond")}</button>`
					: `<button type="button" class="btn btn-xs btn-default" data-open-drawer="${anant.esc(r.task)}">${__("View")}</button>`,
				`${r.reason ? `<div class="anant-quote">${anant.esc(r.reason)}</div>` : ""}${r.note ? `<div class="anant-item-meta">${anant.esc(r.note)}</div>` : ""}`
			))
			.join("");
	};

	const mine = (m) => {
		const rows = []
			.concat(m.extensions.map((e) => ({ dt: "Anant Deadline Extension", name: e.name, title: e.task_subject,
				meta: __("Deadline Extension: {0} days, {1}", [e.extra_days || 0, __(e.workflow_state || "Waiting for approval")]) })))
			.concat(m.handovers.map((h) => ({ dt: "Anant Handover", name: h.name, title: h.task_subject,
				meta: [__(h.handover_type), __(h.status), h.to_name].filter(Boolean).join(" · ") })))
			.concat(m.help.map((h) => ({ dt: "Anant Collaboration Request", name: h.name, title: h.task_subject,
				meta: h.status === "Waiting for approval"
					? __("Collaboration with {0}, pending manager approval", [h.to_name])
					: __("Collaboration, pending response from {0}", [h.to_name]) })));
		if (!rows.length) return anant.ui.empty(__("No open requests."));
		return rows
			.map((r) => anant.ui.item(anant.esc(r.title), anant.esc(r.meta),
				`<button type="button" class="btn btn-xs btn-default" data-withdraw="${anant.esc(r.dt)}" data-name="${anant.esc(r.name)}">${__("Withdraw")}</button>`))
			.join("");
	};
	return render;
});
