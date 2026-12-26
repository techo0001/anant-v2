// Approvals: deadline extensions, hand overs, leaving a task and collaboration requests, in one queue.
// A number strip on top, a search and project filter, and tabs with live counts. Each row shows
// what the request is, who it is from and to, the key detail, and the buttons to decide it.
anant.ui.register("anant-approvals", __("Approvals"), (page) => {
	const state = { tab: null, query: "", project: null, rows: [] };

	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { state.project = project.get_value() || null; draw(); },
	});

	const TABS = [
		{ key: "all", label: __("All pending"), test: (r) => r.actionable },
		{ key: "extension", label: __("Deadline extensions"), test: (r) => r.kind === "extension" },
		{ key: "handover", label: __("Hand overs"), test: (r) => r.kind === "handover" },
		{ key: "leave", label: __("Leaving a task"), test: (r) => r.kind === "leave" },
		{ key: "help", label: __("Collaboration requests"), test: (r) => r.kind === "help" || r.kind === "help_info" },
	];

	const visible = () =>
		state.rows.filter((r) => (!state.project || r.project === state.project) && anant.ui.matches(r, state.query));

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.approvals", {}, (rows) => {
			state.rows = rows || [];
			if (!state.tab) {
				const first = TABS.find((t) => state.rows.some(t.test));
				state.tab = first ? first.key : "all";
			}
			page.$body.html(`
				<div class="anant-approval-cards"></div>
				<section class="anant-section">
					<div class="anant-section-head anant-toolbar">${anant.ui.search(__("Search by task or person"))}</div>
					<div class="anant-section-body">
						<div class="anant-tabs" role="tablist"></div>
						<div class="anant-approval-panel" role="tabpanel"></div>
					</div>
				</section>`);
			page.$body.find("[data-anant-search]").on("input", frappe.utils.debounce(function () {
				state.query = $(this).val() || "";
				draw();
			}, 200));
			page.$body.off(".anant-appr");
			page.$body.on("click.anant-appr", ".anant-tab", function () {
				state.tab = $(this).data("tab");
				draw();
			});
			page.$body.on("click.anant-appr", "[data-decide]", function () {
				const r = state.rows.find((x) => x.name === $(this).data("decide"));
				if (r) anant.dialogs.decide_request(r).then(render);
			});
			// opened from a notification: show that request's tab and its decision dialog
			const want = anant.ui.take_params("open");
			if (want.open) {
				const r = state.rows.find((x) => x.name === want.open);
				const tab = r && TABS.find((t) => t.key !== "all" && t.test(r));
				if (tab) state.tab = tab.key;
				draw();
				if (r && r.actionable && anant.approval_kind(r).method) anant.dialogs.decide_request(r).then(render);
				else if (!r) frappe.msgprint(__("This request is no longer waiting for your decision. Someone may have decided it already, or it was withdrawn."));
				return;
			}
			draw();
		});

	const draw = () => {
		if (!page.$body.find(".anant-approval-panel").length) return;
		const rows = visible();
		const pending = rows.filter((r) => r.actionable);
		page.$body.find(".anant-approval-cards").html(anant.ui.cards([
			{ label: __("Waiting for your decision"), value: pending.length, tone: pending.length ? "late" : "" },
			{ label: __("Deadline extensions"), value: rows.filter((r) => r.kind === "extension").length },
			{ label: __("Hand overs & exits"), value: rows.filter((r) => r.kind === "handover" || r.kind === "leave").length },
			{ label: __("Collaboration requests"), value: rows.filter((r) => r.kind === "help" || r.kind === "help_info").length },
		]));
		page.$body.find(".anant-tabs").html(TABS.map((t) => `<button role="tab" class="anant-tab ${t.key === state.tab ? "active" : ""}"
			data-tab="${t.key}" aria-selected="${t.key === state.tab}">${t.label}<span class="anant-count">${rows.filter(t.test).length}</span></button>`).join(""));
		const tab = TABS.find((t) => t.key === state.tab) || TABS[0];
		const items = rows.filter(tab.test);
		page.$body.find(".anant-approval-panel").html(
			items.length
				? anant.ui.scroll(`<div class="anant-approval-list">${items.map(item).join("")}</div>`, true)
				: anant.ui.empty(state.query || state.project ? __("Nothing matches your search.") : __("Nothing is waiting here."))
		);
	};

	const person = (user, name) => (user ? `<span class="anant-person">${anant.ui.avatar(user)} ${anant.esc(name || user)}</span>` : "");

	const status_pill = (r) => {
		if (r.kind === "help_info") return `<span class="indicator-pill gray">${__("Waiting for invitee")}</span>`;
		if (r.kind === "help") return `<span class="indicator-pill orange">${__("Waiting for PM approval")}</span>`;
		return "";
	};

	const item = (r) => {
		const kind = anant.approval_kind(r);
		const url = anant.ui.safe_url(r.evidence);
		const actions = [];
		if (url) actions.push(`<a class="btn btn-xs btn-default" href="${anant.esc(url)}" target="_blank" rel="noopener noreferrer">${__("Evidence")}</a>`);
		if (r.actionable && kind.method) {
			actions.push(`<button class="btn btn-xs btn-primary" data-decide="${anant.esc(r.name)}">${__("Review & decide")}</button>`);
		} else {
			actions.push(`<a class="btn btn-xs btn-default" href="/desk/task/${encodeURIComponent(r.task)}">${__("Open task")}</a>`);
		}
		return `<div class="anant-approval">
			<div class="anant-approval-type"><span class="indicator-pill ${kind.color} anant-type-pill">${anant.esc(kind.label)}</span></div>
			<div class="anant-approval-task">${anant.ui.task_link(r.task, r.task_subject)}
				<div class="anant-approval-sub">${anant.esc(r.task)}${r.project ? " · " + anant.esc(r.project) : ""} · ${anant.ui.ago(r.creation)}</div>
				<div>${anant.ui.age_pill(r)} ${anant.ui.acting(r)}</div></div>
			<div class="anant-approval-people">${person(r.from_user, r.from_name)}${
				r.to_user ? `<span class="anant-arrow" aria-label="${__("to")}">→</span>${person(r.to_user, r.to_name)}` : ""}</div>
			<div class="anant-approval-detail"><span class="anant-detail-badge">${anant.esc(anant.approval_detail(r))}</span> ${status_pill(r)}
				${anant.cascade_text(r.cascade) ? `<div class="anant-approval-sub">${anant.esc(anant.cascade_text(r.cascade))}</div>` : ""}</div>
			<div class="anant-approval-actions">${actions.join("")}</div>
		</div>`;
	};
	return render;
});
