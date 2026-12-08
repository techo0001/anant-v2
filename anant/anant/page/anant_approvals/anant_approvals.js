// Approvals: extensions, hand overs, leave requests and help requests in one list.
anant.ui.register("anant-approvals", __("Approvals"), (page) => {
	const render = () =>
		anant.ui.load(page, "task.approvals", {}, (rows) => {
			const groups = [
				{ key: "extension", title: __("Deadline extensions") },
				{ key: "handover", title: __("Hand overs") },
				{ key: "leave", title: __("Leaving a task") },
				{ key: "help_info", title: __("Help requests (for your information)") },
			];
			const body = groups
				.map((g) => {
					const items = rows.filter((r) => r.kind === g.key);
					return anant.ui.section(`${g.title} (${items.length})`,
						items.length ? items.map((r) => item(r)).join("") : anant.ui.empty(__("Nothing waiting.")));
				})
				.join("");
			page.$body.html(body);
			page.$body.find("[data-act]").on("click", function () {
				const $b = $(this);
				const method = $b.data("act");
				anant.dialogs.answer(method, $b.data("name"), __("Your decision"), __("Approve"), __("Reject")).then(render);
			});
		});

	const item = (r) => {
		let meta = "";
		let action = "";
		if (r.kind === "extension") {
			meta = __("{0} asks for {1} more days, to {2}. Step {3}: {4}", [
				anant.esc(r.from_name), r.extra_days || 0, anant.ui.date(r.new_end_date), r.step, anant.esc(r.step_label)]);
			action = "task.decide_time";
		} else if (r.kind === "handover" || r.kind === "leave") {
			meta = r.to_name ? __("{0} to {1}", [anant.esc(r.from_name), anant.esc(r.to_name)]) : anant.esc(r.from_name);
			action = "task.decide_handover";
		} else {
			meta = __("{0} asked {1} for help", [anant.esc(r.from_name), anant.esc(r.to_name)]);
		}
		return `<div class="anant-item"><div class="anant-item-main">
			<div class="anant-item-title">${anant.ui.task_link(r.task, r.task_subject)}</div>
			<div class="anant-item-meta">${meta}</div>
			${r.reason ? `<div class="anant-quote">${anant.esc(r.reason)}</div>` : ""}
			${r.evidence ? `<div class="anant-item-meta"><a href="${encodeURI(r.evidence)}" target="_blank" rel="noopener">${__("Evidence")}</a></div>` : ""}
			</div><div class="anant-item-actions">${
				action ? `<button class="btn btn-xs btn-primary" data-act="${action}" data-name="${r.name}">${__("Decide")}</button>` : ""
			}</div></div>`;
	};
	return render;
});
