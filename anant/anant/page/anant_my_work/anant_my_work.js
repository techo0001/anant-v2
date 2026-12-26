// My Work: home for team members.
anant.ui.register("anant-my-work", __("My Work"), (page) => {
	// waiting rows the person answers here (Accept or Decline)
	const ANSWERABLE = ["help", "handover", "delegation"];
	anant.ui.out_of_office_button(page, () => render());
	let open_limit = null;
	const render = () =>
		anant.ui.load(page, "home.my_work", open_limit ? { open_limit } : {}, (d) => {
			const hour = new Date().getHours();
			const greet = hour < 12 ? __("Good morning") : hour < 17 ? __("Good afternoon") : __("Good evening");
			page.$body.html(`
				<div><h2 class="anant-greeting">${greet}${d.first_name ? ", " + anant.esc(d.first_name) : ""}.</h2>
				<p class="anant-sub">${__("Here is what needs you today.")}</p></div>
				${anant.ui.delegation_banner(d.delegation)}
				${anant.ui.cards([
					{ key: "active", label: __("Active tasks"), value: d.counts.open },
					{ key: "late", label: __("Late"), value: d.counts.overdue, tone: d.counts.overdue ? "late" : "" },
					{ key: "week", label: __("Due this week"), value: d.counts.due_this_week },
					{ key: "review", label: __("In review"), value: d.counts.in_review },
					...(d.points_this_month == null ? [] : [{ key: "points", label: __("Points this month"), value: d.points_this_month }]),
				])}
				<div class="anant-grid-2">
					<div class="anant-col-main">
						${(d.focus_today || []).length ? anant.ui.section(__("Focus today"), anant.ui.scroll(focus(d.focus_today)), load(d.my_load)) : ""}
						${anant.ui.section(__("My tasks"), '<div class="anant-stage-tabs"></div>')}</div>
					<div class="anant-col-side">
						${anant.ui.section(__("Waiting on you"), anant.ui.scroll(waiting(d.waiting)))}
						${anant.ui.section(__("My requests"), anant.ui.scroll(mine(d.mine)))}
						<div class="anant-placeholder"><strong>${__("Performance points")}</strong><br>
						${__("Coming later. This space is kept for points once the scoring design is ready.")}</div>
					</div>
				</div>`);
			anant.ui.more_note(page.$body.find(".anant-col-main"), d, (n) => { open_limit = n; render(); });
			const tabs = anant.ui.stage_tabs(page.$body.find(".anant-stage-tabs"), d.by_state || d.by_stage, (rows) =>
				anant.ui.task_rows(rows, { share: true, actions: true, states: d.by_state ? d.states : null }),
				{ states: d.by_state ? d.states : null, all_active: true }
			);
			// each number card shows the tasks it counts, in the All active tab
			const meta = (t) => (d.states || []).find((m) => m.name === (t.display_state || t.workflow_state));
			const today = frappe.datetime.get_today();
			const week = frappe.datetime.add_days(today, 7);
			const CARD = {
				active: [null, null],
				late: [__("Late"), (t) => t.overdue],
				week: [__("Due this week"), (t) => t.exp_end_date && t.exp_end_date >= today && t.exp_end_date <= week],
				review: [__("In review"), (t) => { const m = meta(t); return !!(m && (m.open_review || m.checks_must_pass)); }],
			};
			anant.ui.bind_cards(page.$body.find(".anant-number-cards"), (key) => {
				if (!CARD[key]) return; // Points this month lists no tasks
				const [label, test] = CARD[key];
				tabs.show(anant.ui.ALL_ACTIVE, label, test);
			});
			anant.ui.bind_task_actions(page.$body, () => render());
			anant.ui.bind_delegation(page.$body, render);
			page.$body.find("[data-answer]").on("click", function () {
				const row = (d.waiting || []).find((w) => w.name === $(this).data("name"));
				if (row) answer(row);
			});
			// opened from a notification: show that request's answer dialog straight away
			const want = anant.ui.take_params("answer", "name");
			if (want.name) {
				const row = (d.waiting || []).find((w) => w.name === want.name && ANSWERABLE.includes(w.kind));
				if (row) answer(row);
				else frappe.msgprint(__("This request is no longer waiting for your answer. It may have been answered or withdrawn."));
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
			const intro = `<p>${anant.esc(__("{0} asks you to act for them while they are away ({1}). If you accept, their reviews and approvals show in your queues, marked with their name.", [row.from_name, row.note]))}</p>
				${row.reason ? `<div class="anant-quote">${anant.esc(row.reason)}</div>` : ""}
				<p class="text-muted small">${__("Notes are needed when you decline.")}</p>`;
			anant.dialogs.answer("task.answer_delegation", row.name, __("Act for {0}?", [anant.esc(row.from_name)]), __("Accept"), __("Decline"), intro).then(render);
			return;
		}
		const help = row.kind === "help";
		const method = help ? "task.answer_help" : "task.answer_handover";
		const title = help ? __("Answer collaboration request") : __("Take over this task?");
		const intro = help ? anant.dialogs.help_brief(row) : anant.dialogs.handover_brief(row);
		anant.dialogs.answer(method, row.name, title, __("Accept"), __("Decline"), intro).then(render);
	};

	const load = (l) => l
		? `<span class="anant-item-meta">${__("{0} open in {1} active projects", [l.global_open, l.active_projects])} ${anant.ui.load_pill(l.load_level)}</span>`
		: "";
	const focus = (rows) => rows
		.map((t) => `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title">${anant.ui.task_link(t.name, t.subject)}</div>
			<div class="anant-item-meta">${[t.project, t.exp_end_date ? __("Due {0}", [anant.ui.date(t.exp_end_date)]) : "", ...(t.focus_reasons || [])]
				.filter(Boolean).map((x) => anant.esc(x)).join(" · ")}</div></div></div>`)
		.join("");

	const waiting = (rows) => {
		if (!rows.length) return anant.ui.empty(__("Nothing is waiting on you."));
		return rows
			.map(
				(r) => `<div class="anant-item"><div class="anant-item-main">
				<div class="anant-item-title">${anant.esc(r.title)}</div>
				<div class="anant-item-meta">${r.from_name ? __("From {0}", [anant.esc(r.from_name)]) : anant.ui.task_link(r.task, r.task_subject)}
				${r.share_offered ? " · " + __("{0}% share offered", [r.share_offered]) : ""}</div>
				${r.by_name ? `<div class="anant-item-meta">${r.level_label ? __("Asked by {0} ({1})", [anant.esc(r.by_name), anant.esc(r.level_label)]) : __("Asked by {0}", [anant.esc(r.by_name)])}</div>` : ""}
				${r.reason ? `<div class="anant-quote">${anant.esc(r.reason)}</div>` : ""}
				${r.note ? `<div class="anant-item-meta">${anant.esc(r.note)}</div>` : ""}</div>
				<div class="anant-item-actions">${
					ANSWERABLE.includes(r.kind)
						? `<button class="btn btn-xs btn-primary" data-answer="${anant.esc(r.kind)}" data-name="${anant.esc(r.name)}">${__("Answer")}</button>`
						: `<a class="btn btn-xs btn-default" href="/desk/task/${encodeURIComponent(r.task)}">${__("Open task")}</a>`
				}</div></div>`
			)
			.join("");
	};

	const mine = (m) => {
		const rows = []
			.concat(m.extensions.map((e) => ({ dt: "Anant Deadline Extension", name: e.name, title: __("More time for {0}", [e.task_subject]),
				meta: __("{0} more days, waiting on {1}", [e.extra_days || 0, __(e.workflow_state || "approval")]) })))
			.concat(m.handovers.map((h) => ({ dt: "Anant Handover", name: h.name, title: `${__(h.handover_type)}: ${h.task_subject}`,
				meta: h.to_name ? __("{0}: {1}", [__(h.status), h.to_name]) : __(h.status) })))
			.concat(m.help.map((h) => ({ dt: "Anant Collaboration Request", name: h.name, title: __("Collaboration on {0}", [h.task_subject]),
				meta: h.status === "Waiting for approval"
					? __("Waiting for a manager to approve asking {0}", [h.to_name])
					: __("Waiting on {0}", [h.to_name]) })));
		if (!rows.length) return anant.ui.empty(__("You have no open requests."));
		return rows
			.map(
				(r) => `<div class="anant-item"><div class="anant-item-main"><div class="anant-item-title">${anant.esc(r.title)}</div>
				<div class="anant-item-meta">${anant.esc(r.meta)}</div></div>
				<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-withdraw="${anant.esc(r.dt)}" data-name="${anant.esc(r.name)}">${__("Withdraw")}</button></div></div>`
			)
			.join("");
	};
	return render;
});
