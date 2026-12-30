// Task drawer: a panel that slides in from the right so people can read and act on a task without
// leaving My Work, Team Board, the Review Queue, Approvals or the inspection screens.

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
				${anant.ui.error(__("This task could not be loaded. You may not have the required permission."))}`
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
	if (open && d.is_member && f.enable_handover && !d.open_requests.handover) quick.push(["leave", __("Exit Task")]);
	if (d.can_handover) quick.push(["handover", __("Task Handover")]);

	const steps = open && !d.stopped_by ? d.transitions || [] : [];
	const forward = anant.ui.forward_step(steps);
	const step_btn = (t, primary) => `<button class="btn btn-sm ${primary ? "btn-primary" : "btn-default"}"
		data-drawer-step="${anant.esc(t.action)}">${anant.esc(__(t.action))}</button>`;

	const blocked = (d.blocked_by || []).length
		? `<div class="anant-banner" role="status">${__("Blocked by dependencies: {0}", [
				d.blocked_by.map((b) => `${anant.ui.task_link(b.task, b.subject)} ${anant.ui.pill(b.stage)}`).join(", "),
		  ])}</div>`
		: "";
	const stopped = d.stopped_by
		? `<div class="anant-banner is-red" role="alert">${__("Stop Work Order in force under safety inspection {0}.", [anant.esc(d.stopped_by)])}</div>`
		: "";
	const remarks = d.amendment_remarks && !d.feedback
		? `<div class="anant-callout is-amber"><div class="anant-callout-title">${__("Amendment Remarks")}</div>
			<div>${anant.esc(d.amendment_remarks)}</div></div>`
		: "";

	const overview = `
		${d.description ? `<div class="anant-drawer-desc">${d.description}</div>` : `<p class="text-muted">${__("No description provided.")}</p>`}
		<dl class="anant-summary">
			<dt>${__("Priority")}</dt><dd>${anant.esc(__(d.priority || ""))}</dd>
			<dt>${__("Start Date")}</dt><dd>${anant.esc(anant.ui.date(d.exp_start_date))}</dd>
			<dt>${__("Due Date")}</dt><dd class="${overdue ? "anant-late" : ""}">${anant.esc(anant.ui.date(d.exp_end_date))}${overdue ? " · " + __("Overdue") : ""}</dd>
			<dt>${__("Rework Count")}</dt><dd>${cint(d.rework_count)}</dd>
		</dl>
		${(d.waits_for || []).length || (d.needed_by || []).length
			? `<h4 class="anant-drawer-h">${__("Dependencies")}</h4>${anant.ui.dependency_list(d)}` : ""}
		<div class="anant-drawer-hrow"><h4 class="anant-drawer-h">${__("Attachments")}</h4>
			${d.can_attach ? `<button type="button" class="btn btn-xs btn-default" data-attach>${__("Attach File")}</button>` : ""}</div>
		${(d.attachments || []).length ? anant.ui.file_list(d.attachments) : `<p class="text-muted">${__("No attachments.")}</p>`}
		<h4 class="anant-drawer-h">${__("Comments")}</h4>
		<div class="anant-comment-box"><div class="anant-comment-input" data-comment></div>
			<button type="button" class="btn btn-xs btn-default" data-add-comment>${__("Add Comment")}</button></div>
		${(d.comments || []).map((c) => `<div class="anant-comment">${anant.ui.avatar(c.by, "small", c.by_name)}<div><div class="anant-item-meta">
			<b>${anant.esc(c.by_name)}</b> · ${anant.ui.ago(c.on)}</div><div class="anant-comment-text">${c.html}</div></div></div>`).join("")
			|| `<p class="text-muted">${__("No comments.")}</p>`}`;

	const users = d.team.length
		? anant.ui.table(
			[{ label: __("User"), cls: "anant-col-main-cell" }, { label: __("Role"), width: "30%" }, { label: __("Work Share"), width: "24%" }],
			d.team.map((m) => ({ cells: [anant.ui.person(m.user, m.name), anant.esc(anant.ui.role_label(m.member_role)), `${m.share || 0}%`] }))
		)
		: anant.ui.empty(__("No Task Owner assigned. A project manager can assign one through Task Handover or in the Users tab of the task."));

	const reviews = (d.rounds || []).map((r) => `<div class="anant-item"><div class="anant-item-main">
		<div class="anant-item-title">${__("Review Round {0}", [r.round_no])} · <span class="indicator-pill ${r.status === "Approved" ? "green" : r.status === "Sent back" ? "orange" : "purple"}">${__(r.status)}</span></div>
		${r.submission_notes ? `<div class="anant-quote">${anant.esc(r.submission_notes)}</div>` : ""}
		${anant.ui.review_steps(r.steps)}
		${r.decision_notes && !(r.steps || []).length ? `<div class="anant-item-meta">${__("Decision by {0}: {1}", [anant.esc(r.decided_by_name), __(r.decision || "")])}</div><div class="anant-quote">${anant.esc(r.decision_notes)}</div>` : ""}
		</div></div>`).join("");
	const checks = (d.checks || []).map((c) => {
		const data = `data-name="${anant.esc(c.name)}" data-dt="${anant.esc(c.doctype)}"`;
		const button = (label, attrs) => `<button type="button" class="btn btn-xs btn-default" ${attrs}>${label}</button>`;
		let main = "";
		const items = [];
		if (["Open", "Postponed"].includes(c.status) && c.can_record) main = button(__("Record Results"), `data-record="${anant.esc(c.name)}" data-dt="${anant.esc(c.doctype)}"`);
		else if (c.can_recheck) main = button(__("Re-inspect"), `data-check-act="recheck" ${data}`);
		if (c.can_raise_action) items.push({ label: __("Raise Corrective Action"), attrs: `data-check-act="action" ${data}` });
		if (c.quality_action) items.push({ label: __("Corrective Measures"), attrs: `data-check-act="fixes" data-name="${anant.esc(c.quality_action)}"` });
		if (["Passed", "Failed", "Re-inspected", "Waived"].includes(c.status)) items.push({ label: __("Print Certificate"), attrs: `data-check-act="print" ${data}` });
		if (c.can_stop) items.push({ label: __("Issue Stop Work Order"), attrs: `data-check-act="stop" ${data}`, danger: true });
		return anant.ui.item(
			`${anant.esc(c.template)} <span class="indicator-pill ${{ Passed: "green", Failed: "red", Open: "blue", Postponed: "orange", Waived: "gray", "Re-inspected": "green" }[c.status] || "gray"} anant-pill">${__(c.status)}</span>`,
			[__(c.kind === "Safety" ? "Safety inspection" : "Quality inspection"), anant.esc(c.inspector_name || __("Unassigned")),
				c.due_date ? __("Due {0}", [anant.ui.date(c.due_date)]) : ""].filter(Boolean).join(" · "),
			main || items.length ? anant.ui.row_actions(main, items, c.template) : ""
		);
	}).join("");
	const activity = (d.activity || []).map((a) => `<div class="anant-activity-row"><span class="anant-item-meta">${anant.ui.ago(a.on)} · ${anant.esc(a.user_name)}</span>
		<div>${anant.esc(a.summary)}</div></div>`).join("") || `<p class="text-muted">${__("No activity recorded.")}</p>`;

	const tabs = [
		["overview", __("Overview"), overview],
		["users", __("Users"), users],
		["reviews", __("Reviews & Inspections"), (reviews || "") + (checks || "") || anant.ui.empty(__("No reviews or inspections recorded."))],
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
			${quick.length ? anant.ui.row_actions("", quick.map(([k, label]) => ({ label, attrs: `data-quick="${k}"` })), d.subject) : ""}
			<a class="btn btn-sm btn-link" href="/desk/task/${encodeURIComponent(task)}" target="_blank" rel="noopener">${__("Open Full Form")}</a>
		</div>
		${remarks}
		<div class="anant-tabs" role="tablist">${tabs.map(([k, label], i) => `<button role="tab" type="button" class="anant-tab ${i ? "" : "active"}" data-dtab="${k}" aria-selected="${!i}">${label}</button>`).join("")}</div>
		${tabs.map(([k, , html], i) => `<div class="anant-drawer-tab" data-dpanel="${k}" ${i ? "hidden" : ""}>${html}</div>`).join("")}
	`);

	// The standard comment editor: @ mentions someone who can open this task, and they are notified.
	// What is typed stays when the drawer reloads after another action.
	const editor = frappe.ui.form.make_control({
		parent: $root.find("[data-comment]"),
		df: { fieldtype: "Comment", fieldname: "comment" },
		render_input: true,
		only_input: true,
		no_wrapper: true,
		enable_mentions: true,
		get_mention_options() {
			const options = Object.getPrototypeOf(this).get_mention_options.call(this);
			options.source = frappe.utils.debounce((search_term, show) => {
				anant.get("task.mention_users", { task, search_term }).then((users) => show(users || [], search_term));
			}, 300);
			return options;
		},
	});
	const draft = $root.data("anant-draft");
	if (draft) editor.set_value(draft);
	editor.quill.root.dataset.placeholder = __("Add a comment. Type @ to mention a user.");
	editor.quill.root.setAttribute("aria-label", __("Add a comment"));
	editor.quill.on("text-change", () => $root.data("anant-draft", editor.quill.getText().trim() ? editor.quill.root.innerHTML : ""));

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
	$b.on("click.anant-drawer-body", "[data-check-act]", function (e) {
		e.preventDefault();
		const $btn = $(this);
		const name = $btn.data("name");
		const dt = $btn.data("dt");
		const act = $btn.data("check-act");
		if (act === "print") return window.open(anant.ui.certificate_url({ doctype: dt, name }), "_blank", "noopener");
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
		const content = editor.get_value() || "";
		if (!strip_html(content).trim() && !content.includes("<img")) return;
		anant.call("task.add_comment", { task, content, rich: 1 }, $(this)).then(() => {
			$root.removeData("anant-draft");
			anant.drawer.load(task, $root, changed);
		});
	});
	$b.on("click.anant-drawer-body", "[data-attach]", () => {
		// several files report one by one: reload once after the last
		const reload = frappe.utils.debounce(() => anant.drawer.load(task, $root, changed), 400);
		new frappe.ui.FileUploader({ doctype: "Task", docname: task, folder: "Home/Attachments", on_success: reload });
	});
};
