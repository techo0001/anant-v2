// Task drawer: a panel that slides in from the right so people can read and act on a task without
// leaving My Work, Team Board, the Review Queue, Approvals or the check screens.

frappe.provide("anant.drawer");

anant.drawer.close = () => {
	const $d = $(".anant-drawer-root");
	if (!$d.length) return;
	$d.removeClass("is-open");
	$(document).off("keydown.anant-drawer");
	setTimeout(() => $d.remove(), 200);
	if (anant.drawer._return_focus) $(anant.drawer._return_focus).trigger("focus");
};

anant.drawer.open = (task, opts = {}) => {
	anant.drawer._return_focus = document.activeElement;
	$(".anant-drawer-root").remove();
	const $root = $(`<div class="anant-drawer-root">
		<div class="anant-drawer-backdrop" data-close></div>
		<aside class="anant-drawer" role="dialog" aria-modal="true" aria-label="${__("Task")}" tabindex="-1">
			<div class="anant-drawer-body">${anant.ui.loading(5)}</div>
		</aside></div>`).appendTo(document.body);
	requestAnimationFrame(() => $root.addClass("is-open"));
	$root.on("click", "[data-close]", () => anant.drawer.close());
	$(document).on("keydown.anant-drawer", (e) => {
		if (e.key === "Escape" && !$(".modal.show").length) anant.drawer.close();
	});
	const changed = () => {
		if (opts.on_change) opts.on_change();
		anant.drawer.load(task, $root, changed);
	};
	anant.drawer.load(task, $root, changed);
	$root.find(".anant-drawer").trigger("focus");
};

anant.drawer.load = (task, $root, changed) =>
	anant
		.get("task.drawer_detail", { task })
		.then((d) => anant.drawer.render(d, $root, changed))
		.catch((e) => {
			console.error(e);
			$root.find(".anant-drawer-body").html(
				`<div class="anant-drawer-head"><button class="btn btn-xs btn-default anant-drawer-close" data-close aria-label="${__("Close")}">&times;</button></div>
				${anant.ui.error(__("This task could not be loaded. You may not have access to it."))}`
			);
		});

anant.drawer.render = (d, $root, changed) => {
	const task = d.task;
	const open = !["Done", "Cancelled"].includes(d.stage);
	const me = d.team.find((m) => m.user === frappe.session.user);
	const f = d.features;
	const overdue = d.exp_end_date && open && String(d.exp_end_date).slice(0, 10) < frappe.datetime.get_today();

	// quick actions
	const quick = [];
	if (open && d.is_member && f.enable_extensions && !d.open_requests.extension) quick.push(["time", __("Deadline Extension")]);
	if (open && d.is_member && f.enable_handover && !d.open_requests.handover) quick.push(["leave", __("Leave this task")]);
	if (d.can_handover) quick.push(["handover", __("Hand over task")]);

	const steps = open && !d.stopped_by ? d.transitions || [] : [];
	const forward = anant.ui.forward_step(steps);
	const step_btn = (t, primary) => `<button class="btn btn-sm ${primary ? "btn-primary" : t.needs_reason ? "btn-default anant-btn-warn" : "btn-default"}"
		data-drawer-step="${anant.esc(t.action)}">${anant.esc(__(t.action))}</button>`;

	const blocked = (d.blocked_by || []).length
		? `<div class="anant-banner" role="status">${__("Waiting for other tasks: {0}", [
				d.blocked_by.map((b) => `${anant.ui.task_link(b.task, b.subject)} ${anant.ui.pill(b.stage)}`).join(", "),
		  ])}</div>`
		: "";
	const stopped = d.stopped_by
		? `<div class="anant-banner is-red" role="alert">${__("Work is stopped by safety inspection {0}.", [anant.esc(d.stopped_by)])}</div>`
		: "";
	const remarks = d.amendment_remarks && !d.feedback
		? `<div class="anant-callout is-amber"><div class="anant-callout-title">${__("Amendment Remarks")}</div>
			<div>${anant.esc(d.amendment_remarks)}</div></div>`
		: "";

	const overview = `
		${d.description ? `<div class="anant-drawer-desc">${d.description}</div>` : `<p class="text-muted">${__("No description.")}</p>`}
		<dl class="anant-summary">
			<dt>${__("Priority")}</dt><dd>${anant.esc(__(d.priority || ""))}</dd>
			<dt>${__("Start")}</dt><dd>${anant.esc(anant.ui.date(d.exp_start_date))}</dd>
			<dt>${__("Due")}</dt><dd class="${overdue ? "anant-late" : ""}">${anant.esc(anant.ui.date(d.exp_end_date))}${overdue ? " · " + __("Late") : ""}</dd>
			<dt>${__("Rework count")}</dt><dd>${cint(d.rework_count)}</dd>
		</dl>
		${(d.waits_for || []).length || (d.needed_by || []).length
			? `<h4 class="anant-drawer-h">${__("Dependencies")}</h4>${anant.ui.dependency_list(d)}` : ""}
		${(d.attachments || []).length ? `<h4 class="anant-drawer-h">${__("Attachments")}</h4><ul class="anant-plain-list">${d.attachments
			.map((a) => {
				const url = anant.ui.safe_url(a.file_url);
				return `<li>${url ? `<a href="${anant.esc(url)}" target="_blank" rel="noopener">${anant.esc(a.file_name || a.name)}</a>` : anant.esc(a.file_name || a.name)}</li>`;
			})
			.join("")}</ul>` : ""}
		<h4 class="anant-drawer-h">${__("Comments")}</h4>
		<div class="anant-comment-box"><textarea class="form-control" rows="2" data-comment placeholder="${__("Add a comment")}" aria-label="${__("Add a comment")}"></textarea>
			<button class="btn btn-xs btn-default" data-add-comment>${__("Comment")}</button></div>
		${(d.comments || []).map((c) => `<div class="anant-comment">${anant.ui.avatar(c.by)}<div><div class="anant-item-meta">
			<b>${anant.esc(c.by_name)}</b> · ${anant.ui.ago(c.on)}</div><div class="anant-comment-text">${anant.esc(c.text)}</div></div></div>`).join("")
			|| `<p class="text-muted">${__("No comments yet.")}</p>`}`;

	const users = d.team.length
		? `<div class="anant-rows">${d.team.map((m) => `<div class="anant-row"><div class="anant-row-main">${anant.ui.avatar(m.user)} ${anant.esc(m.name)}</div>
			<div>${anant.esc(__(m.member_role))}</div><div>${m.share || 0}%</div></div>`).join("")}</div>`
		: anant.ui.empty(__("No Task Owner yet. A project manager can set one with Hand over task, or in the Users tab of the task."));

	const reviews = (d.rounds || []).map((r) => `<div class="anant-item"><div class="anant-item-main">
		<div class="anant-item-title">${__("Review round {0}", [r.round_no])} · <span class="indicator-pill ${r.status === "Approved" ? "green" : r.status === "Sent back" ? "orange" : "purple"}">${__(r.status)}</span></div>
		${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
		${anant.ui.review_steps(r.steps)}
		${r.decision_notes && !(r.steps || []).length ? `<div class="anant-item-meta">${__("{0} decided: {1}", [anant.esc(r.decided_by_name), __(r.decision || "")])}</div><div class="anant-quote">${anant.esc(r.decision_notes)}</div>` : ""}
		</div></div>`).join("");
	const checks = (d.checks || []).map((c) => `<div class="anant-item"><div class="anant-item-main">
		<div class="anant-item-title">${__(c.kind === "Safety" ? "Safety inspection" : "Quality inspection")}: ${anant.esc(c.template)}
		<span class="indicator-pill ${{ Passed: "green", Failed: "red", Open: "blue", Postponed: "orange", Waived: "gray", "Re-inspected": "green" }[c.status] || "gray"}">${__(c.status)}</span></div>
		<div class="anant-item-meta">${anant.esc(c.inspector_name || __("No one assigned yet"))}${c.due_date ? " · " + __("Due {0}", [anant.ui.date(c.due_date)]) : ""}</div></div>
		<div class="anant-item-actions">${["Open", "Postponed"].includes(c.status) && c.can_record ? `<button class="btn btn-xs btn-primary" data-record="${anant.esc(c.name)}" data-dt="${anant.esc(c.doctype)}">${__("Record")}</button>` : ""}
		${c.can_recheck ? `<button class="btn btn-xs btn-primary" data-check-act="recheck" data-name="${anant.esc(c.name)}" data-dt="${anant.esc(c.doctype)}">${__("Re-inspect")}</button>` : ""}
		${c.can_raise_action ? `<button class="btn btn-xs btn-default" data-check-act="action" data-name="${anant.esc(c.name)}" data-dt="${anant.esc(c.doctype)}">${__("Raise corrective action")}</button>` : ""}
		${c.quality_action ? `<button class="btn btn-xs btn-default" data-check-act="fixes" data-name="${anant.esc(c.quality_action)}">${__("Fixes")}</button>` : ""}
		${c.can_stop ? `<button class="btn btn-xs btn-danger" data-check-act="stop" data-name="${anant.esc(c.name)}">${__("Stop work")}</button>` : ""}
		${["Passed", "Failed", "Re-inspected", "Waived"].includes(c.status) ? `<a class="btn btn-xs btn-default" target="_blank" rel="noopener"
			href="${anant.ui.certificate_url(c)}">${__("Print PDF")}</a>` : ""}</div></div>`).join("");
	const activity = (d.activity || []).map((a) => `<div class="anant-activity-row"><span class="anant-item-meta">${anant.ui.ago(a.on)} · ${anant.esc(a.user_name)}</span>
		<div>${anant.esc(a.summary)}</div></div>`).join("") || `<p class="text-muted">${__("Nothing yet.")}</p>`;

	const tabs = [
		["overview", __("Overview & Comments"), overview],
		["users", __("Users"), users],
		["reviews", __("Reviews & Inspections"), (reviews || "") + (checks || "") || anant.ui.empty(__("No reviews or inspections yet."))],
		["activity", __("Activity"), activity],
	];

	$root.find(".anant-drawer-body").html(`
		<div class="anant-drawer-head">
			<div class="anant-drawer-title">
				<h2>${anant.esc(d.subject)}</h2>
				<div class="anant-drawer-meta"><span class="anant-mono">${anant.esc(task)}</span>
					${d.project ? `<span class="anant-badge">${anant.esc(d.project)}</span>` : ""}
					${anant.ui.state_pill(d.display_state || d.stage, d.states)}
					${d.exp_end_date ? `<span class="${overdue ? "anant-late" : "text-muted"}">${__("Due {0}", [anant.ui.date(d.exp_end_date)])}</span>` : ""}
					${anant.ui.level_badge(d.review_level)} ${anant.ui.rework_badge(d.rework_count)} ${anant.ui.blocked_badge(d.blocked_by)}</div>
			</div>
			<button class="btn btn-xs btn-default anant-drawer-close" data-close aria-label="${__("Close")}">&times;</button>
		</div>
		${stopped}${blocked}
		${d.states ? anant.ui.track(d.display_state, d.states) : anant.ui.track(d.stage)}
		${anant.ui.feedback(d.feedback)}
		<div class="anant-drawer-actions">
			${forward ? step_btn(forward, true) : ""}
			${steps.filter((t) => t !== forward).map((t) => step_btn(t, false)).join("")}
			${quick.length ? `<div class="dropdown anant-more"><button class="btn btn-sm btn-default" data-toggle="dropdown" data-bs-toggle="dropdown"
				aria-haspopup="true" aria-expanded="false">${__("More")}</button><ul class="dropdown-menu dropdown-menu-right dropdown-menu-end">${quick
				.map(([k, label]) => `<li><a class="dropdown-item" href="#" data-quick="${k}">${label}</a></li>`).join("")}</ul></div>` : ""}
			<a class="btn btn-sm btn-link" href="/desk/task/${encodeURIComponent(task)}" target="_blank" rel="noopener">${__("Open the full task form ↗")}</a>
		</div>
		${remarks}
		<div class="anant-tabs" role="tablist">${tabs.map(([k, label], i) => `<button role="tab" class="anant-tab ${i ? "" : "active"}" data-dtab="${k}" aria-selected="${!i}">${label}</button>`).join("")}</div>
		${tabs.map(([k, , html], i) => `<div class="anant-drawer-tab" data-dpanel="${k}" ${i ? "hidden" : ""}>${html}</div>`).join("")}
	`);

	// the body stays across reloads, so drop the last render's handlers first
	const $b = $root.find(".anant-drawer-body").off(".anant-drawer-body");
	$b.on("click.anant-drawer-body", "[data-dtab]", function () {
		const k = $(this).data("dtab");
		$b.find("[data-dtab]").removeClass("active").attr("aria-selected", "false");
		$(this).addClass("active").attr("aria-selected", "true");
		$b.find("[data-dpanel]").attr("hidden", true);
		$b.find(`[data-dpanel="${k}"]`).attr("hidden", false);
	});
	$b.on("click.anant-drawer-body", "[data-drawer-step]", function () {
		const step = steps.find((t) => t.action === String($(this).data("drawer-step")));
		if (step) anant.dialogs.run_step(task, step).then(changed);
	});
	$b.on("click.anant-drawer-body", "[data-quick]", function (e) {
		e.preventDefault();
		const k = $(this).data("quick");
		if (k === "help") anant.dialogs.ask_for_help(task, me && me.share).then(changed);
		if (k === "time") anant.dialogs.ask_for_time(task, d.exp_end_date).then(changed);
		if (k === "leave") anant.dialogs.leave(task, d.exit_checklist).then(changed);
		if (k === "handover") anant.dialogs.hand_over(task, d.team).then(changed);
	});
	$b.on("click.anant-drawer-body", "[data-record]", function () {
		anant.dialogs.record_check($(this).data("dt"), $(this).data("record")).then(changed);
	});
	$b.on("click.anant-drawer-body", "[data-check-act]", function () {
		const $btn = $(this);
		const name = $btn.data("name");
		const dt = $btn.data("dt");
		const act = $btn.data("check-act");
		if (act === "recheck") return anant.call("task.recheck", { doctype: dt, name }, $btn).then(changed);
		if (act === "action")
			return anant.call("task.corrective_action", { doctype: dt, name }, $btn).then((r) => {
				anant.drawer.close();
				frappe.set_route("Form", "Quality Action", r.name);
			});
		if (act === "fixes") return anant.dialogs.fixes(name).then(changed);
		if (act === "stop") return anant.dialogs.stop_work(name).then(changed);
	});
	$b.on("click.anant-drawer-body", "[data-add-comment]", function () {
		const text = $b.find("[data-comment]").val();
		if (!(text || "").trim()) return;
		anant.call("task.add_comment", { task, content: text }, $(this)).then(() => anant.drawer.load(task, $root, changed));
	});
};
