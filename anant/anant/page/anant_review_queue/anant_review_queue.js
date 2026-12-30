// Review Queue: reviewers recommend, project managers decide. One row per review round, with the
// workflow's own steps for the person at that level: the step that moves the work on is the row's
// button, the others are in its menu. A row opens to show the review chain, the submission remarks
// and the history. Tabs: rounds that need me, rounds with other reviewers (managers), and other
// workflow steps pending with me.
anant.ui.register("anant-review-queue", __("Review Queue"), (page) => {
	// what the person picked stays while the page refreshes
	const view = { tab: "mine", query: "", project: "", sort: "oldest", sla: "", open: new Set() };
	let data = null;

	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { view.project = project.get_value() || ""; draw(); },
	});
	anant.ui.out_of_office_button(page, () => render());

	const render = () =>
		anant.ui.load(page, "task.review_queue", {}, (d) => {
			data = d;
			page.$body.html(`<div class="anant-rq-cards"></div>${anant.ui.panel(
				"",
				`${anant.ui.search(__("Search task, project or user"))}
				${anant.ui.select("data-sort", __("Sort by"), [
					["oldest", __("Oldest First")], ["newest", __("Newest First")], ["sla", __("SLA Priority")],
				], view.sort)}`
			)}`);
			page.$body.find("[data-anant-search]").val(view.query);
			bind();
			draw();
		});

	// ------------------------------------------------------------------ what the list shows

	const hours_left = (r) => {
		if (!r || r.age_hours == null || !r.sla_hours) return null;
		if (r.sla_due_by) return (frappe.datetime.str_to_obj(r.sla_due_by) - new Date()) / 3.6e6;
		return Number(r.sla_hours) - Number(r.age_hours);
	};
	const SLA_LABEL = { near: __("SLA at Risk"), over: __("SLA Breached") };

	const sorted = (rows, since) => {
		const at = (r) => String(r[since] || r.creation || "");
		const urgency = (r) => (anant.ui.sla_state(r) === "over" ? -Infinity : hours_left(r) ?? Infinity);
		const by = {
			newest: (a, b) => at(b).localeCompare(at(a)),
			sla: (a, b) => {
				const [x, y] = [urgency(a), urgency(b)];
				return x === y ? at(a).localeCompare(at(b)) : x < y ? -1 : 1;
			},
			oldest: (a, b) => at(a).localeCompare(at(b)),
		};
		return rows.slice().sort(by[view.sort] || by.oldest);
	};

	const shown = (rows) =>
		rows.filter(
			(r) =>
				(!view.project || r.project === view.project) &&
				anant.ui.matches({ ...r, owner_name: r.submitted_by_name }, view.query)
		);

	const draw = () => {
		if (!data || !page.$body.find(".anant-panel").length) return;
		const rounds = shown(data.rounds || []);
		const mine = rounds.filter((r) => r.needs_my_action);
		const others = rounds.filter((r) => !r.needs_my_action);
		const steps = shown(data.waiting_steps || []);
		const near = mine.filter((r) => anant.ui.sla_state(r) === "near");
		const over = mine.filter((r) => anant.ui.sla_state(r) === "over");
		page.$body.find(".anant-rq-cards").html(anant.ui.cards([
			{ key: "mine", label: __("Pending My Action"), value: mine.length },
			{ key: "near", label: SLA_LABEL.near, value: near.length, tone: near.length ? "near" : "" },
			{ key: "over", label: SLA_LABEL.over, value: over.length, tone: over.length ? "late" : "" },
			{ key: "others", label: __("With Other Reviewers"), value: others.length },
		]));
		const tabs = [
			{ key: "mine", label: __("Pending My Action"), rows: mine },
			...((data.rounds || []).some((r) => !r.needs_my_action) || data.can_decide
				? [{ key: "others", label: __("With Other Reviewers"), rows: others }] : []),
			{ key: "steps", label: __("Other Workflow Steps"), rows: steps },
		];
		if (!tabs.some((t) => t.key === view.tab)) view.tab = "mine";
		if (view.tab !== "mine") view.sla = "";
		page.$body.find(".anant-tabs").html(
			anant.ui.tab_buttons(tabs.map((t) => ({ key: t.key, label: t.label, count: t.rows.length })), view.tab)
		);
		const rows = view.sla ? { near, over }[view.sla] : tabs.find((t) => t.key === view.tab).rows;
		const chip = view.sla ? anant.ui.filter_chip(SLA_LABEL[view.sla]) : "";
		page.$body.find(".anant-panel-body").html(chip + anant.ui.scroll(list(rows), true));
	};

	const list = (rows) => {
		if (!rows.length) {
			if (view.query || view.project || view.sla) return anant.ui.empty(__("No records match the current filters."));
			return anant.ui.empty({
				mine: __("No reviews are pending your action."),
				others: __("No reviews are pending with other reviewers."),
				steps: __("No other workflow steps are pending your action."),
			}[view.tab]);
		}
		if (view.tab === "steps") return steps_table(sorted(rows, "modified"));
		return rounds_table(sorted(rows, "submitted_on"));
	};

	// ------------------------------------------------------------------ review rounds

	const rounds_table = (rows) =>
		anant.ui.table(
			[
				{ cls: "anant-col-toggle", width: "40px" },
				{ label: __("Task"), cls: "anant-col-main-cell" },
				{ label: __("Submitted By"), width: "16%" },
				{ label: __("Review Level"), width: "20%" },
				{ label: __("Pending For"), width: "15%" },
				{ cls: "anant-col-actions", width: "19%" },
			],
			rows.map((r) => {
				const open = view.open.has(r.name);
				return {
					cells: [
						`<button type="button" class="btn btn-xs anant-toggle ${open ? "is-open" : ""}" data-toggle-round="${anant.esc(r.name)}"
							aria-expanded="${open}" aria-label="${anant.esc(__("Review details of {0}", [r.task_subject || r.task]))}">${frappe.utils.icon("chevron-right", "sm")}</button>`,
						`${anant.ui.task_link(r.task, r.task_subject)}
						<div class="anant-row-sub">${[anant.esc(r.project || ""), __("Round {0}", [r.round_no])].filter(Boolean).join(" · ")} ${anant.ui.acting(r)}</div>`,
						`${anant.esc(r.submitted_by_name || "")}<span class="anant-sub-line">${anant.ui.ago(r.submitted_on)}</span>`,
						level_cell(r),
						anant.ui.age_pill(r),
						round_actions(r),
					],
					detail: open ? details(r) : "",
				};
			})
		);

	const level_cell = (r) => {
		const levels = r.levels || [];
		const roles = (r.current_roles || []).join(", ");
		const sub = [
			r.multi_level && levels.length > 1 ? __("Level {0} of {1}", [r.current_level, levels.length]) : "",
			r.needs_my_action ? "" : anant.esc(roles),
		].filter(Boolean).join(" · ");
		return `<span class="indicator-pill ${r.status === "Recommended" ? "blue" : "purple"} anant-pill">${anant.esc(
			__(r.current_state || r.status || "")
		)}</span>${sub ? `<span class="anant-sub-line">${sub}</span>` : ""}`;
	};

	// The step that moves the work on is the button; the others, the details and the task are in the menu.
	const round_actions = (r) => {
		const name = anant.esc(r.name);
		let button = "";
		const items = [];
		if (r.needs_my_action && data.has_workflow) {
			const steps = (r.actions || []).filter((t) => t.stage !== "Cancelled");
			const forward = steps.find((t) => !t.needs_reason);
			const attrs = (t) => `data-round="${name}" data-level-step="${anant.esc(t.action)}"`;
			if (forward) button = `<button type="button" class="btn btn-xs btn-default" ${attrs(forward)}>${anant.esc(__(forward.action))}</button>`;
			steps.filter((t) => t !== forward).forEach((t) => items.push({ label: __(t.action), attrs: attrs(t) }));
		} else if (r.needs_my_action) {
			if (data.can_decide) button = `<button type="button" class="btn btn-xs btn-default" data-decide="${name}">${__("Decide")}</button>`;
			if (data.can_recommend && r.status === "Waiting for review") {
				if (button) items.push({ label: __("Recommend"), attrs: `data-recommend="${name}"` });
				else button = `<button type="button" class="btn btn-xs btn-default" data-recommend="${name}">${__("Recommend")}</button>`;
			}
		}
		items.push({ label: view.open.has(r.name) ? __("Hide Review Details") : __("View Review Details"), attrs: `data-toggle-round="${name}"` });
		items.push({ label: __("Open Task Form"), attrs: `data-open-task="${anant.esc(r.task)}"` });
		return anant.ui.row_actions(button, items, r.task_subject || r.task);
	};

	// The review chain: every level of the workflow, completed (with who acted), current, or upcoming.
	const chain = (r) => {
		const levels = r.levels || [];
		if (!r.multi_level || levels.length < 2) return "";
		const cells = levels.map((l) => {
			const step = [...(r.steps || [])].reverse().find((s) => Number(s.level) === Number(l.level));
			const roles = (l.roles || []).join(", ");
			let tone = "is-next";
			let note = roles;
			if (Number(l.level) === Number(r.current_level)) {
				tone = "is-current";
				note = r.needs_my_action ? __("Pending your action") : roles ? __("Pending with {0}", [roles]) : __("Pending");
			} else if (step) {
				tone = step.outcome === "Skipped" ? "is-skipped" : "is-done";
				note = step.outcome === "Skipped" ? __("Skipped") : `${__(step.outcome)} · ${step.by_name || ""}`;
			}
			return `<li class="anant-chain-level ${tone}"${tone === "is-current" ? ' aria-current="step"' : ""}>
				<span class="anant-chain-dot" aria-hidden="true">${tone === "is-done" ? frappe.utils.icon("check", "xs") : anant.esc(l.level)}</span>
				<div class="anant-chain-text"><div class="anant-chain-state">${anant.esc(__(l.workflow_state || l.label))}</div>
				<div class="anant-chain-note">${anant.esc(note)}</div></div></li>`;
		});
		return `<ol class="anant-chain" aria-label="${__("Review Levels")}">${cells.join("")}</ol>`;
	};

	const details = (r) => {
		const block = (title, html) => (html ? `<div class="anant-detail-block"><h4>${title}</h4>${html}</div>` : "");
		const legacy = !(r.steps || []).length && r.recommendation
			? `<div>${__("{0}: {1}", [anant.esc(r.reviewer_name), __(r.recommendation)])}</div>
				${r.reviewer_notes ? `<div class="anant-quote">${anant.esc(r.reviewer_notes)}</div>` : ""}`
			: "";
		const earlier = (r.earlier || [])
			.map((e) => `<li>${__("Round {0}: {1}", [e.round_no, __(e.decision || "Open")])}${e.decision_notes ? ` · ${anant.esc(e.decision_notes)}` : ""}</li>`)
			.join("");
		return `<div class="anant-detail">
			${chain(r)}
			${block(__("Submission Remarks"), r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>`
				: `<div class="text-muted">${__("No remarks provided.")}</div>`)}
			${block(__("Attachments"), (r.attachments || []).length ? anant.ui.file_list(r.attachments)
				: `<div class="text-muted">${__("No attachments.")}</div>`)}
			${block(__("Actions in This Round"), anant.ui.review_steps(r.steps) || legacy)}
			${block(__("Previous Rounds"), earlier ? `<ul class="anant-plain-list">${earlier}</ul>` : "")}</div>`;
	};

	// ------------------------------------------------------------------ other workflow steps

	const steps_table = (rows) =>
		anant.ui.table(
			[
				{ label: __("Task"), cls: "anant-col-main-cell" },
				{ label: __("Status"), width: "24%" },
				{ label: __("Last Updated"), width: "18%" },
				{ cls: "anant-col-actions", width: "22%" },
			],
			rows.map((t) => {
				const attrs = (s) => `data-task="${anant.esc(t.name)}" data-other-step="${anant.esc(s.action)}"`;
				const forward = t.actions.find((s) => !s.needs_reason);
				return {
					cells: [
						`${anant.ui.task_link(t.name, t.subject)}${t.project ? `<div class="anant-row-sub">${anant.esc(t.project)}</div>` : ""}`,
						`<span class="indicator-pill orange anant-pill">${anant.esc(__(t.workflow_state))}</span>`,
						`<span class="text-muted">${anant.ui.ago(t.modified)}</span>`,
						anant.ui.row_actions(
							forward ? `<button type="button" class="btn btn-xs btn-default" ${attrs(forward)}>${anant.esc(__(forward.action))}</button>` : "",
							[
								...t.actions.filter((s) => s !== forward).map((s) => ({ label: __(s.action), attrs: attrs(s) })),
								{ label: __("Open Task Form"), attrs: `data-open-task="${anant.esc(t.name)}"` },
							],
							t.subject || t.name
						),
					],
				};
			})
		);

	// ------------------------------------------------------------------ clicks

	const bind = () => {
		const $b = page.$body.off(".anant-rq");
		const on = (selector, fn) =>
			$b.on("click.anant-rq", selector, function (e) {
				e.preventDefault();
				fn($(this));
			});
		anant.ui.bind_cards($b, (key) => {
			view.tab = key === "others" ? "others" : "mine";
			view.sla = ["near", "over"].includes(key) ? key : "";
			draw();
		});
		$b.on("input.anant-rq", "[data-anant-search]", frappe.utils.debounce(function () {
			view.query = $(this).val() || "";
			draw();
		}, 200));
		$b.on("change.anant-rq", "[data-sort]", function () {
			view.sort = $(this).val() || "oldest";
			draw();
		});
		on(".anant-tab", ($t) => {
			view.tab = String($t.data("tab"));
			view.sla = "";
			draw();
		});
		on("[data-clear-filter]", () => {
			view.sla = "";
			draw();
		});
		on("[data-toggle-round]", ($t) => {
			const name = String($t.data("toggle-round"));
			if (!view.open.delete(name)) view.open.add(name);
			draw();
		});
		on("[data-open-task]", ($t) => frappe.set_route("Form", "Task", String($t.data("open-task"))));
		on("[data-recommend]", ($t) => anant.dialogs.recommend($t.data("recommend")).then(render));
		on("[data-decide]", ($t) => anant.dialogs.decide($t.data("decide")).then(render));
		on("[data-level-step]", ($t) => {
			const r = data.rounds.find((x) => x.name === $t.data("round"));
			const step = r && (r.actions || []).find((t) => t.action === String($t.data("level-step")));
			if (step) anant.dialogs.level_action(r.name, step, r.current_roles).then(render);
		});
		on("[data-other-step]", ($t) => {
			const t = data.waiting_steps.find((x) => x.name === $t.data("task"));
			const step = t && t.actions.find((s) => s.action === String($t.data("other-step")));
			if (step) anant.dialogs.run_step(t.name, step).then(render);
		});
	};

	return render;
});
