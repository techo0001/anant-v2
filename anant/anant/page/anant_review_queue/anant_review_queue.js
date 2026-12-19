// Review Queue: reviewers recommend, project managers decide. With a review chain in the task
// workflow (for example Tech Lead review, then Team Lead approval), each round shows its levels as a
// chain (done, waiting on you, next) and the workflow's own steps for the person at that level.
// Summary cards on top, then tabs: rounds that need me, rounds waiting on other roles (managers),
// and other workflow steps waiting on me.
anant.ui.register("anant-review-queue", __("Review Queue"), (page) => {
	// what the person picked stays while the page refreshes
	const view = { tab: "mine", query: "", project: "", sort: "oldest", open: new Set() };
	let data = null;

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.review_queue", {}, (d) => {
			data = d;
			draw();
		});

	// ------------------------------------------------------------------ helpers

	const hours_left = (r) => {
		if (!r || r.age_hours == null || !r.sla_hours) return null;
		if (r.sla_due_by) return (frappe.datetime.str_to_obj(r.sla_due_by) - new Date()) / 3.6e6;
		return Number(r.sla_hours) - Number(r.age_hours);
	};
	const is_over = (r) => Number(r.sla_breached) === 1;
	const is_near = (r) => !is_over(r) && r.sla_hours && Number(r.age_hours) >= Number(r.sla_hours) * 0.75;

	const wait_pill = (r) => {
		if (r.age_hours == null) return "";
		const h = Number(r.age_hours);
		const waited = h >= 48 ? __("Waiting {0}d", [Math.floor(h / 24)]) : __("Waiting {0}h", [h]);
		const left = hours_left(r);
		let extra = "";
		if (is_over(r)) extra = __("Over service level");
		else if (left != null && left > 0) extra = left >= 48 ? __("{0}d left", [Math.floor(left / 24)]) : __("{0}h left", [Math.max(1, Math.round(left))]);
		const tone = is_over(r) ? "is-over" : is_near(r) ? "is-near" : "";
		return `<span class="anant-rq-wait ${tone}" title="${anant.esc(__("Service level: {0} hours", [r.sla_hours || ""]))}">
			${frappe.utils.icon("clock", "xs")}${anant.esc(waited)}${extra ? ` · ${anant.esc(extra)}` : ""}</span>`;
	};

	const projects = () =>
		[...new Set([...(data.rounds || []).map((r) => r.project), ...(data.waiting_steps || []).map((t) => t.project)].filter(Boolean))].sort();

	const sorted = (rows, since) => {
		const out = rows.slice();
		const at = (r) => String(r[since] || r.creation || "");
		if (view.sort === "newest") out.sort((a, b) => at(b).localeCompare(at(a)));
		else if (view.sort === "sla")
			out.sort((a, b) => {
				const la = is_over(a) ? -Infinity : hours_left(a) ?? Infinity;
				const lb = is_over(b) ? -Infinity : hours_left(b) ?? Infinity;
				return la - lb;
			});
		else out.sort((a, b) => at(a).localeCompare(at(b)));
		return out;
	};

	const shown = (rows, since) =>
		sorted(
			rows.filter(
				(r) =>
					(!view.project || r.project === view.project) &&
					anant.ui.matches({ ...r, owner_name: r.submitted_by_name }, view.query)
			),
			since
		);

	// ------------------------------------------------------------------ the page

	const draw = () => {
		const d = data;
		const rounds = d.rounds || [];
		const waiting = d.waiting_steps || [];
		const mine = rounds.filter((r) => r.needs_my_action);
		const others = rounds.filter((r) => !r.needs_my_action);
		const tabs = [
			{ key: "mine", label: __("Needs my action"), rows: mine },
			...(others.length || d.can_decide ? [{ key: "others", label: __("Waiting on other roles"), rows: others }] : []),
			...(waiting.length ? [{ key: "steps", label: __("Other steps"), rows: waiting }] : []),
		];
		if (!tabs.some((t) => t.key === view.tab)) view.tab = "mine";
		const tab = tabs.find((t) => t.key === view.tab);
		const list = view.tab === "steps" ? shown(tab.rows, "modified") : shown(tab.rows, "submitted_on");

		const cards = anant.ui.cards([
			{ key: "mine", label: __("Needs my action"), value: mine.length },
			{ key: "sla-near", label: __("Close to service level"), value: mine.filter(is_near).length, tone: mine.some(is_near) ? "near" : "" },
			{ key: "sla-over", label: __("Over service level"), value: mine.filter(is_over).length, tone: mine.some(is_over) ? "late" : "" },
			{ key: "others", label: __("Waiting on other roles"), value: others.length },
		]);
		const tablist = `<div class="anant-rq-tabs" role="tablist">${tabs
			.map(
				(t) => `<button type="button" class="anant-rq-tab ${t.key === view.tab ? "is-active" : ""}" role="tab"
				aria-selected="${t.key === view.tab}" data-tab="${t.key}">${anant.esc(t.label)}
				<span class="anant-rq-count">${t.rows.length}</span></button>`
			)
			.join("")}</div>`;
		const project_opts = projects();
		const tools = `<div class="anant-rq-tools">
			${anant.ui.search(__("Search task, project or person"))}
			${project_opts.length > 1 ? `<select class="form-control input-sm" data-rq-project aria-label="${__("Project")}">
				<option value="">${__("All projects")}</option>
				${project_opts.map((p) => `<option value="${anant.esc(p)}" ${p === view.project ? "selected" : ""}>${anant.esc(p)}</option>`).join("")}
			</select>` : ""}
			<select class="form-control input-sm" data-rq-sort aria-label="${__("Sort")}">
				<option value="oldest" ${view.sort === "oldest" ? "selected" : ""}>${__("Oldest first")}</option>
				<option value="newest" ${view.sort === "newest" ? "selected" : ""}>${__("Newest first")}</option>
				<option value="sla" ${view.sort === "sla" ? "selected" : ""}>${__("Closest to service level")}</option>
			</select></div>`;

		let body;
		if (!list.length) {
			const empty = {
				mine: rounds.length || waiting.length ? __("Nothing is waiting for you.") : __("Nothing is waiting for review."),
				others: __("No rounds are waiting on other roles."),
				steps: __("No other workflow steps are waiting on you."),
			}[view.tab];
			body = anant.ui.empty(view.query || view.project ? __("Nothing matches this search.") : empty);
		} else if (view.tab === "steps") {
			body = `<div class="anant-rq-list">${list.map(step_card).join("")}</div>`;
		} else {
			body = `<div class="anant-rq-list">${list.map((r) => round_card(r, d)).join("")}</div>`;
		}

		page.$body.html(`${cards}<div class="anant-rq-bar">${tablist}${tools}</div>${body}`);
		page.$body.find("[data-anant-search]").val(view.query);
		bind(d, waiting);
	};

	// redraw after typing stops, and put the cursor back in the search box
	const search_later = frappe.utils.debounce(() => {
		draw();
		const el = page.$body.find("[data-anant-search]")[0];
		if (el) {
			el.focus();
			el.setSelectionRange(view.query.length, view.query.length);
		}
	}, 250);

	const bind = (d, waiting) => {
		const $b = page.$body;
		anant.ui.bind_cards($b.find(".anant-number-cards"), (key) => {
			if (key === "others") view.tab = "others";
			else {
				view.tab = "mine";
				if (key !== "mine") view.sort = "sla";
			}
			draw();
		});
		$b.find("[data-tab]").on("click", function () {
			view.tab = String($(this).data("tab"));
			draw();
		});
		$b.find("[data-anant-search]").on("input", function () {
			view.query = $(this).val() || "";
			search_later();
		});
		$b.find("[data-rq-project]").on("change", function () {
			view.project = $(this).val() || "";
			draw();
		});
		$b.find("[data-rq-sort]").on("change", function () {
			view.sort = $(this).val() || "oldest";
			draw();
		});
		$b.find("[data-rq-history]").on("click", function () {
			const name = String($(this).data("rq-history"));
			view.open.has(name) ? view.open.delete(name) : view.open.add(name);
			draw();
		});
		$b.find("[data-recommend]").on("click", function () {
			anant.dialogs.recommend($(this).data("recommend")).then(render);
		});
		$b.find("[data-decide]").on("click", function () {
			anant.dialogs.decide($(this).data("decide")).then(render);
		});
		$b.find("[data-level-step]").on("click", function () {
			const r = d.rounds.find((x) => x.name === $(this).data("round"));
			const step = r && (r.actions || []).find((t) => t.action === String($(this).data("level-step")));
			if (step) anant.dialogs.level_action(r.name, step, r.current_roles).then(render);
		});
		$b.find("[data-other-step]").on("click", function () {
			const t = waiting.find((x) => x.name === $(this).data("task"));
			const step = t && t.actions.find((s) => s.action === String($(this).data("other-step")));
			if (step) anant.dialogs.run_step(t.name, step).then(render);
		});
	};

	// ------------------------------------------------------------------ one round

	// The review chain: every level of the workflow, marked done (with who acted), current, or next.
	const chain = (r) => {
		const levels = r.levels || [];
		if (!r.multi_level || levels.length < 2) return "";
		const steps = r.steps || [];
		const cells = levels.map((l) => {
			const step = [...steps].reverse().find((s) => Number(s.level) === Number(l.level));
			const roles = (l.roles || []).join(", ");
			let tone, note;
			if (Number(l.level) === Number(r.current_level)) {
				tone = "is-current";
				note = r.needs_my_action
					? l.final ? __("Your decision") : __("Your recommendation")
					: roles ? __("Waiting on {0}", [roles]) : __("Waiting");
			} else if (step) {
				tone = step.outcome === "Skipped" ? "is-skipped" : "is-done";
				note = step.outcome === "Skipped"
					? __("Skipped")
					: `${__(step.outcome)} · ${anant.esc(step.by_name || "")}${step.on ? ", " + anant.ui.ago(step.on) : ""}`;
			} else {
				tone = "is-next";
				note = l.final ? __("Decides after this") : __("Next");
			}
			return `<li class="anant-rq-level ${tone}">
				<div class="anant-rq-level-head"><span class="anant-rq-dot" aria-hidden="true">${tone === "is-done" ? frappe.utils.icon("check", "xs") : anant.esc(l.level)}</span>
				${anant.esc(__("Level {0}", [l.level]))}${roles ? ` · ${anant.esc(roles)}` : ""}</div>
				<div class="anant-rq-level-state">${anant.esc(__(l.workflow_state || l.label))}</div>
				<div class="anant-rq-level-note">${tone === "is-done" ? note : anant.esc(note)}</div></li>`;
		});
		return `<ol class="anant-rq-chain" aria-label="${__("Review levels")}" style="--anant-rq-cols: ${levels.length}">${cells.join("")}</ol>`;
	};

	// A one-level review (or no workflow): a single line saying where the round stands.
	const status_line = (r) => {
		if (r.multi_level && (r.levels || []).length > 1) return "";
		const roles = (r.current_roles || []).join(", ");
		const text = r.needs_my_action
			? r.status === "Recommended" ? __("Recommended. Your decision.") : __("Waiting for your review.")
			: roles ? __("Waiting on {0}", [roles]) : __(r.status || "");
		return `<div class="anant-rq-status"><span class="indicator-pill ${r.status === "Recommended" ? "blue" : "purple"}">${anant.esc(
			__(r.current_state || r.status)
		)}</span> <span>${anant.esc(text)}</span></div>`;
	};

	const history = (r) => {
		const earlier = (r.earlier || [])
			.map((e) => `<li>${__("Round {0}: {1}", [e.round_no, __(e.decision || "Open")])}${e.decision_notes ? ` · ${anant.esc(e.decision_notes)}` : ""}</li>`)
			.join("");
		const legacy = !(r.steps || []).length && r.recommendation
			? `<div class="anant-item-meta">${__("{0} recommends: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>
				${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}`
			: "";
		const steps = anant.ui.review_steps(r.steps);
		if (!steps && !legacy && !earlier) return `<div class="anant-rq-history"><div class="anant-item-meta">${__("No steps in this round yet.")}</div></div>`;
		return `<div class="anant-rq-history">
			${steps || legacy ? `<div class="anant-rq-history-title">${__("This round")}</div>${steps}${legacy}` : ""}
			${earlier ? `<div class="anant-rq-history-title">${__("Earlier rounds")}</div><ul class="anant-rq-earlier">${earlier}</ul>` : ""}</div>`;
	};

	const buttons = (r, d) => {
		if (d.has_workflow) {
			if (!r.needs_my_action) return "";
			const steps = (r.actions || []).filter((t) => t.stage !== "Cancelled");
			const forward = steps.find((t) => !t.needs_reason);
			// the steps that send work back first, the step that moves it on last and strongest
			return [...steps.filter((t) => t !== forward), ...(forward ? [forward] : [])]
				.map((t) => `<button class="btn btn-sm ${t === forward ? "btn-primary" : "btn-default anant-btn-warn"}" data-round="${anant.esc(r.name)}"
					data-level-step="${anant.esc(t.action)}">${anant.esc(__(t.action))}</button>`)
				.join("");
		}
		if (!r.needs_my_action) return "";
		const out = [];
		if (d.can_recommend && r.status === "Waiting for review")
			out.push(`<button class="btn btn-sm btn-default" data-recommend="${anant.esc(r.name)}">${__("Recommend")}</button>`);
		if (d.can_decide) out.push(`<button class="btn btn-sm btn-primary" data-decide="${anant.esc(r.name)}">${__("Decide")}</button>`);
		return out.join("");
	};

	const round_card = (r, d) => {
		const open = view.open.has(r.name);
		const has_history = (r.steps || []).length || (r.earlier || []).length || r.recommendation;
		return `<article class="anant-rq-card">
			<div class="anant-rq-main">
				<div class="anant-rq-head">
					<div class="anant-rq-title">
						<div>${anant.ui.task_link(r.task, r.task_subject)} <span class="anant-rq-round">${__("Round {0}", [r.round_no])}</span> ${anant.ui.acting(r)}</div>
						<div class="anant-item-meta">${r.project ? `${anant.esc(r.project)} · ` : ""}${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} · ${anant.ui.ago(r.submitted_on)}</div>
					</div>
					${wait_pill(r)}
				</div>
				${chain(r)}${status_line(r)}
				${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
				${open ? history(r) : ""}
			</div>
			<div class="anant-rq-foot">
				<div class="anant-rq-links">
					<a href="/desk/task/${encodeURIComponent(r.task)}">${__("Open task")}</a>
					${has_history ? `<button type="button" class="btn btn-link btn-xs" data-rq-history="${anant.esc(r.name)}" aria-expanded="${open}">
						${open ? __("Hide history") : __("Show history")}</button>` : ""}
				</div>
				<div class="anant-rq-actions">${buttons(r, d)}</div>
			</div></article>`;
	};

	// ------------------------------------------------------------------ other steps

	const step_card = (t) => `<article class="anant-rq-card">
		<div class="anant-rq-main"><div class="anant-rq-head"><div class="anant-rq-title">
			<div>${anant.ui.task_link(t.name, t.subject)} <span class="indicator-pill orange">${anant.esc(__(t.workflow_state))}</span></div>
			<div class="anant-item-meta">${t.project ? `${anant.esc(t.project)} · ` : ""}${__("Last changed {0}", [anant.ui.ago(t.modified)])}</div>
		</div></div></div>
		<div class="anant-rq-foot">
			<div class="anant-rq-links"><a href="/desk/task/${encodeURIComponent(t.name)}">${__("Open task")}</a></div>
			<div class="anant-rq-actions">${t.actions
				.map((s) => `<button class="btn btn-sm btn-primary" data-task="${anant.esc(t.name)}"
				data-other-step="${anant.esc(s.action)}">${anant.esc(__(s.action))}</button>`)
				.join("")}</div>
		</div></article>`;

	return render;
});
