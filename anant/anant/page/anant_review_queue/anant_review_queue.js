// Review Queue: reviewers recommend, project managers decide. With a review chain in the task
// workflow (for example Tech Lead review, then Team Lead approval), each round shows its level and
// the workflow's own steps for the person at that level.
anant.ui.register("anant-review-queue", __("Review Queue"), (page) => {
	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.review_queue", {}, (d) => {
			const waiting = d.waiting_steps || [];
			if (!d.rounds.length && !waiting.length) {
				page.$body.html(anant.ui.section(__("Submitted work"), anant.ui.empty(__("Nothing is waiting for review."))));
				return;
			}
			// rounds the person can act on now, and (for managers) rounds waiting on other roles
			const mine = d.rounds.filter((r) => r.needs_my_action);
			const others = d.rounds.filter((r) => !r.needs_my_action);
			page.$body.html(
				anant.ui.section(__("Needs my action ({0})", [mine.length]),
					mine.length ? anant.ui.scroll(mine.map((r) => item(r, d)).join(""), true) : anant.ui.empty(__("Nothing is waiting for you."))) +
				(others.length ? anant.ui.section(__("Waiting on other roles ({0})", [others.length]), anant.ui.scroll(others.map((r) => item(r, d)).join(""))) : "") +
				(waiting.length ? anant.ui.section(__("Other steps waiting on you ({0})", [waiting.length]), anant.ui.scroll(waiting.map(other).join(""))) : "")
			);
			page.$body.find("[data-recommend]").on("click", function () {
				anant.dialogs.recommend($(this).data("recommend")).then(render);
			});
			page.$body.find("[data-decide]").on("click", function () {
				anant.dialogs.decide($(this).data("decide")).then(render);
			});
			page.$body.find("[data-level-step]").on("click", function () {
				const r = d.rounds.find((x) => x.name === $(this).data("round"));
				const step = r && (r.actions || []).find((t) => t.action === String($(this).data("level-step")));
				if (step) anant.dialogs.level_action(r.name, step, r.current_roles).then(render);
			});
			page.$body.find("[data-other-step]").on("click", function () {
				const t = waiting.find((x) => x.name === $(this).data("task"));
				const step = t && t.actions.find((s) => s.action === String($(this).data("other-step")));
				if (step) anant.dialogs.run_step(t.name, step).then(render);
			});
		});

	const level_buttons = (r) => {
		const steps = (r.actions || []).filter((t) => t.stage !== "Cancelled");
		if (!steps.length) return "";
		const forward = steps.find((t) => !t.needs_reason);
		return steps
			.map((t) => `<button class="btn btn-xs ${t === forward ? "btn-primary" : "btn-default anant-btn-warn"}" data-round="${anant.esc(r.name)}"
				data-level-step="${anant.esc(t.action)}">${anant.esc(__(t.action))}</button>`)
			.join("");
	};

	const item = (r, d) => {
		const earlier = (r.earlier || [])
			.map((e) => `<div class="anant-item-meta">${__("Round {0}: {1}", [e.round_no, __(e.decision || "Open")])}
				${e.decision_notes ? ` · ${anant.esc(e.decision_notes)}` : ""}</div>`)
			.join("");
		const btns = [];
		const waiting_on = (r.current_roles || []).length
			? __("Waiting on {0}", [anant.esc(r.current_roles.join(", "))])
			: __("Waiting for {0}", [anant.esc(r.current_state || r.current_label || "")]);
		if (d.has_workflow) {
			// the workflow's own buttons, for example Recommend Approval or Approve
			btns.push((r.needs_my_action && level_buttons(r)) || `<span class="text-muted small">${waiting_on}</span>`);
		} else if (r.needs_my_action) {
			if (d.can_recommend && r.status === "Waiting for review")
				btns.push(`<button class="btn btn-xs btn-default" data-recommend="${anant.esc(r.name)}">${__("Recommend")}</button>`);
			if (d.can_decide) btns.push(`<button class="btn btn-xs btn-primary" data-decide="${anant.esc(r.name)}">${__("Decide")}</button>`);
		}
		return `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title">${anant.ui.task_link(r.task, r.task_subject)} · ${__("Round {0}", [r.round_no])}
				${r.current_state ? `<span class="indicator-pill purple">${anant.esc(__(r.current_state))}</span>` : ""}
				${anant.ui.level_badge(r) || `<span class="indicator-pill ${r.status === "Recommended" ? "blue" : "purple"}">${__(r.status)}</span>`}
				${anant.ui.age_pill(r)} ${anant.ui.acting(r)}</div>
			<div class="anant-item-meta">${anant.esc(r.project || "")} · ${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} ${anant.ui.ago(r.submitted_on)}</div>
			${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
			${(r.steps || []).length ? anant.ui.review_steps(r.steps) : `
			${r.recommendation ? `<div class="anant-item-meta">${__("{0} recommends: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>` : ""}
			${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}`}
			${earlier}</div>
			<div class="anant-item-actions">
				<a class="btn btn-xs btn-default" href="/desk/task/${encodeURIComponent(r.task)}">${__("Open task")}</a>${btns.join("")}</div></div>`;
	};

	const other = (t) => `<div class="anant-item"><div class="anant-item-main">
		<div class="anant-item-title">${anant.ui.task_link(t.name, t.subject)} <span class="indicator-pill orange">${anant.esc(t.workflow_state)}</span></div>
		<div class="anant-item-meta">${anant.esc(t.project || "")} · ${anant.ui.ago(t.modified)}</div></div>
		<div class="anant-item-actions">${t.actions.map((s) => `<button class="btn btn-xs btn-primary" data-task="${anant.esc(t.name)}"
			data-other-step="${anant.esc(s.action)}">${anant.esc(__(s.action))}</button>`).join("")}</div></div>`;
	return render;
});
