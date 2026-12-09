// Review Queue: reviewers recommend, project managers decide.
anant.ui.register("anant-review-queue", __("Review Queue"), (page) => {
	const render = () =>
		anant.ui.load(page, "task.review_queue", {}, (d) => {
			if (!d.rounds.length) {
				page.$body.html(anant.ui.section(__("Submitted work"), anant.ui.empty(__("Nothing is waiting for review."))));
				return;
			}
			page.$body.html(anant.ui.section(__("Submitted work ({0})", [d.rounds.length]),
				anant.ui.scroll(d.rounds.map((r) => item(r, d)).join(""), true)));
			page.$body.find("[data-recommend]").on("click", function () {
				anant.dialogs.recommend($(this).data("recommend")).then(render);
			});
			page.$body.find("[data-decide]").on("click", function () {
				anant.dialogs.decide($(this).data("decide")).then(render);
			});
		});

	const item = (r, d) => {
		const earlier = (r.earlier || [])
			.map((e) => `<div class="anant-item-meta">${__("Round {0}: {1}", [e.round_no, __(e.decision || "Open")])}
				${e.decision_notes ? ` · ${anant.esc(e.decision_notes)}` : ""}</div>`)
			.join("");
		const btns = [];
		if (d.can_recommend && r.status === "Waiting for review")
			btns.push(`<button class="btn btn-xs btn-default" data-recommend="${r.name}">${__("Recommend")}</button>`);
		if (d.can_decide) btns.push(`<button class="btn btn-xs btn-primary" data-decide="${r.name}">${__("Decide")}</button>`);
		return `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title">${anant.ui.task_link(r.task, r.task_subject)} · ${__("Round {0}", [r.round_no])}
				<span class="indicator-pill ${r.status === "Recommended" ? "blue" : "purple"}">${__(r.status)}</span>
				${anant.ui.age_pill(r)} ${anant.ui.acting(r)}</div>
			<div class="anant-item-meta">${anant.esc(r.project || "")} · ${__("Submitted by {0}", [anant.esc(r.submitted_by_name)])} ${anant.ui.ago(r.submitted_on)}</div>
			${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
			${r.recommendation ? `<div class="anant-item-meta">${__("{0} recommends: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>` : ""}
			${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}
			${earlier}</div>
			<div class="anant-item-actions">
				<a class="btn btn-xs btn-default" href="/app/task/${encodeURIComponent(r.task)}">${__("Open task")}</a>${btns.join("")}</div></div>`;
	};
	return render;
});
