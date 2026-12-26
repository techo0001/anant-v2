// Anant shared UI: stage pills and track, page shell with a sidebar that follows permissions, states and helpers.
// Uses Frappe's own controls, indicator colours and dialogs so Anant looks like the rest of the desk.

frappe.provide("anant.ui");

anant.STAGES = [
	{ key: "Not started", color: "gray", css: "ns" },
	{ key: "In progress", color: "blue", css: "ip" },
	{ key: "In review", color: "purple", css: "ir" },
	{ key: "Changes needed", color: "orange", css: "cn" },
	{ key: "Done", color: "green", css: "dn" },
	{ key: "Cancelled", color: "light-gray", css: "cx" },
];

// What a person may do in Anant: role permissions on Anant's records (see Role Permission
// Manager). The boot info carries the keys the signed-in person has.
anant.ACCESS = {
	SETUP: "setup",
	DECIDE: "decide",
	REVIEW: "review",
	QUALITY: "inspect_quality",
	SAFETY: "inspect_safety",
	WORK: "work",
	REPORTS: "reports",
	MANAGE_QUALITY: "manage_quality",
	MANAGE_SAFETY: "manage_safety",
	ASSIGN: "assign",
	HANDOVER: "handover",
	LEVEL_REVIEW: "level_review", // a role that takes a review step in the live workflow
};
anant.ACCESS_LABELS = {
	SETUP: __("Set up Anant"),
	DECIDE: __("Decide on reviews and approve requests"),
	REVIEW: __("Review submitted work"),
	QUALITY: __("Carry out quality inspections"),
	SAFETY: __("Carry out safety inspections"),
	WORK: __("Work on tasks"),
	REPORTS: __("View reports"),
	MANAGE_QUALITY: __("Manage quality inspections"),
	MANAGE_SAFETY: __("Manage safety inspections"),
	ASSIGN: __("Assign task users"),
	HANDOVER: __("Nominate hand over"),
	LEVEL_REVIEW: __("A review step in the task workflow"),
};

// Screens in sidebar order, with the permissions that show them and, for some, the feature switch
// in Anant Settings that has to be on. hide_without_access: the sidebar link itself is hidden from
// people without one of those permissions.
anant.SCREENS = [
	{ route: "anant-my-work", label: __("My Work"), icon: "house", access: ["WORK"] },
	{ route: "anant-team-board", label: __("Team Board"), icon: "layout-dashboard", access: ["DECIDE"] },
	{ route: "anant-approvals", label: __("Approvals"), icon: "inbox", access: ["DECIDE"] },
	{ route: "anant-review-queue", label: __("Review Queue"), icon: "clipboard-check", access: ["REVIEW", "DECIDE", "LEVEL_REVIEW"],
		feature: "enable_reviews", feature_label: __("Reviews"), hide_without_access: true },
	{ route: "anant-quality-inspections", label: __("Quality inspections"), icon: "badge-check", access: ["QUALITY", "MANAGE_QUALITY", "DECIDE"],
		feature: "enable_quality_checks", feature_label: __("Quality inspections"), hide_without_access: true },
	{ route: "anant-safety-inspections", label: __("Safety inspections"), icon: "shield-check", access: ["SAFETY", "MANAGE_SAFETY", "DECIDE"],
		feature: "enable_safety_checks", feature_label: __("Safety inspections"), hide_without_access: true },
	{ route: "query-report/Anant Task Delivery", label: __("Reports"), icon: "chart-column", access: ["REPORTS"] },
	{ route: "anant-settings", label: __("Settings"), icon: "sliders-horizontal", access: ["SETUP"], hide_without_access: true },
	{ route: "anant-help", label: __("Help"), icon: "circle-question-mark", access: Object.keys(anant.ACCESS) },
];

anant.boot = () => frappe.boot.anant || { access: [], features: {} };
anant.can = (key) => (anant.boot().access || []).includes(anant.ACCESS[key] || key);
anant.feature = (key) => !!(anant.boot().features || {})[key];

anant.esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

// Screens whose feature is switched off in Anant Settings leave the sidebar, and so do screens
// marked hide_without_access for people without their permission. Frappe builds the sidebar on the
// server from page roles alone, so this is a style rule on the screen's link; it keeps working when
// the desk redraws the sidebar. Run again after Anant Settings is saved.
anant.ui.hide_switched_off = () => {
	const off = anant.SCREENS.filter(
		(s) => (s.feature && !anant.feature(s.feature)) || (s.hide_without_access && !s.access.some((d) => anant.can(d)))
	);
	const css = off
		.map((s) => `.sidebar-item-container:has(a.item-anchor[href$="/${s.route}"]) { display: none; }`)
		.join("\n");
	let $style = $("#anant-switched-off");
	if (!$style.length) $style = $('<style id="anant-switched-off"></style>').appendTo("head");
	$style.text(css);
};
$(() => frappe.boot && anant.ui.hide_switched_off());

anant.ui.stage = (key) => anant.STAGES.find((s) => s.key === key) || anant.STAGES[0];

anant.ui.pill = (stage) => {
	const s = anant.ui.stage(stage);
	return `<span class="indicator-pill ${s.color} anant-pill">${__(s.key)}</span>`;
};

// A workflow state pill in its colour (Workflow State style). Falls back to the stage
// pill for older data.
anant.ui.state_meta = (name, states) => (states || []).find((s) => s.name === name);
anant.ui.state_pill = (name, states) => {
	const m = anant.ui.state_meta(name, states);
	if (!m) return anant.STAGES.some((s) => s.key === name) ? anant.ui.pill(name) : `<span class="indicator-pill gray anant-pill">${anant.esc(__(name || ""))}</span>`;
	return `<span class="indicator-pill ${anant.esc(m.color || "gray")} anant-pill">${anant.esc(__(m.name))}</span>`;
};
anant.ui.role_badges = (roles) =>
	(roles || []).map((r) => `<span class="anant-role-badge">${anant.esc(__(r))}</span>`).join(" ");

// The workflow's own states as a track, in workflow order, any number of them.
anant.ui.native_track = (current, states, opts = {}) => {
	const cur = anant.ui.state_meta(current, states);
	if (cur && cur.is_cancelled) {
		return `<div class="anant-track anant-track-cancelled" role="img" aria-label="${__("State")}: ${anant.esc(current)}">
			${anant.ui.state_pill(current, states)}</div>`;
	}
	const order = states.filter((s) => !s.is_cancelled);
	const idx = order.findIndex((s) => s.name === current);
	const reached = (i) => {
		if (idx < 0) return false;
		if (cur && cur.is_rework) {
			// sent back: the work states before it count, review and done states after it do not
			return i === idx || (i < idx && !order[i].open_review && !order[i].checks_must_pass && !order[i].is_rework);
		}
		return i <= idx && !order[i].is_rework;
	};
	const segs = order
		.map(
			(s, i) => `<div class="anant-track-seg ${reached(i) ? "is-color-" + anant.esc(s.color || "gray") : ""} ${
				s.name === current ? "is-current" : ""
			}" title="${anant.esc(__(s.name))}">
				<span class="anant-track-bar"></span>
				${opts.compact ? "" : `<span class="anant-track-label">${anant.esc(__(s.name))}</span>`}
			</div>`
		)
		.join("");
	return `<div class="anant-track anant-track-native ${opts.compact ? "anant-track-compact" : ""}" role="img"
		style="--anant-track-cols: ${order.length}" aria-label="${__("State")}: ${anant.esc(__(current || ""))}">${segs}</div>`;
};

// The track: the one visual device repeated on every screen. With the workflow's states
// (track(state, states, opts)) it shows them; track(stage, opts) still shows the six stages.
anant.ui.track = (current, states_or_opts = {}, more = {}) => {
	if (Array.isArray(states_or_opts)) return anant.ui.native_track(current, states_or_opts, more);
	const opts = states_or_opts;
	const order = anant.STAGES.filter((s) => s.key !== "Cancelled");
	if (current === "Cancelled") {
		return `<div class="anant-track anant-track-cancelled" role="img" aria-label="${__("Stage")}: ${__("Cancelled")}">
			${anant.ui.pill("Cancelled")}</div>`;
	}
	const idx = order.findIndex((s) => s.key === current);
	const reached = (i) => {
		if (current === "Changes needed") return i <= 1 || i === 3; // went back from review
		return i <= idx && order[i].key !== "Changes needed";
	};
	const segs = order
		.map(
			(s, i) => `<div class="anant-track-seg ${reached(i) ? "is-" + s.css : ""} ${
				s.key === current ? "is-current" : ""
			}">
				<span class="anant-track-bar"></span>
				${opts.compact ? "" : `<span class="anant-track-label">${__(s.key)}</span>`}
			</div>`
		)
		.join("");
	return `<div class="anant-track ${opts.compact ? "anant-track-compact" : ""}" role="img"
		aria-label="${__("Stage")}: ${__(current || "Not started")}">${segs}</div>`;
};

anant.ui.avatar = (user, size = "small") => (user ? frappe.avatar(user, `avatar-${size}`) : "");

anant.ui.date = (d) => (d ? frappe.datetime.str_to_user(String(d).slice(0, 10)) : "");
anant.ui.ago = (d) => (d ? comment_when(d) : "");

// A task title. A plain click opens the task drawer on the same screen; Ctrl/Cmd-click (or a
// middle click) still opens the standard form in a new tab.
anant.ui.task_link = (name, subject) =>
	`<a href="/desk/task/${encodeURIComponent(name)}" class="anant-task-link" data-anant-task="${anant.esc(name)}">${anant.esc(subject || name)}</a>`;

// How long something has waited, amber when it is getting close and red over its service level.
anant.ui.age_pill = (r) => {
	if (r == null || r.age_hours == null) return "";
	const h = Number(r.age_hours);
	const label = h >= 48 ? __("Waiting {0}d", [Math.floor(h / 24)]) : __("Waiting {0}h", [h]);
	const over = Number(r.sla_breached) === 1;
	const near = !over && r.sla_hours && h >= r.sla_hours * 0.75;
	return `<span class="anant-age ${over ? "is-over" : near ? "is-near" : ""}" title="${anant.esc(
		__("Service level: {0} hours", [r.sla_hours || ""])
	)}">${anant.esc(label)}${over ? " · " + __("Over service level") : ""}</span>`;
};

// "Acting as delegate for ..." when someone works on another person's queue while they are away.
// How loaded a person is, across all their active projects (services/focus.py).
anant.ui.load_pill = (level) => {
	const color = { Light: "gray", Balanced: "green", Heavy: "orange", Overloaded: "red" }[level];
	return color ? `<span class="indicator-pill ${color} anant-pill">${__(level)}</span>` : "";
};

anant.ui.acting = (r) =>
	r && r.acting_for ? `<span class="anant-acting">${__("Acting as delegate for {0}", [anant.esc(r.acting_for_name || r.acting_for)])}</span>` : "";

// "You are away" and "You are acting for ..." notes at the top of a home screen.
anant.ui.delegation_banner = (info) => {
	if (!info) return "";
	const parts = [];
	(info.away || []).forEach((a) =>
		parts.push(`<div class="anant-banner anant-delegation" role="status"><span>${(a.status === "Waiting for answer"
			? __("Out of office {0} to {1}. Waiting for {2} to accept.", [anant.esc(anant.ui.date(a.from_date)), anant.esc(anant.ui.date(a.to_date)), anant.esc(a.to_name || a.to_user)])
			: __("Out of office {0} to {1}. {2} acts for you.", [anant.esc(anant.ui.date(a.from_date)), anant.esc(anant.ui.date(a.to_date)), anant.esc(a.to_name || a.to_user)]))}</span>
			<button class="btn btn-xs btn-default" data-end-delegation="${anant.esc(a.name)}">${__("End now")}</button></div>`)
	);
	(info.acting_for || []).forEach((a) =>
		parts.push(`<div class="anant-banner anant-delegation" role="status"><span class="anant-acting">${__("Acting as delegate for {0}", [
			anant.esc(a.name || a.user)])}</span><span class="text-muted small">${__("Their reviews and approvals show in your queues, marked with their name.")}</span></div>`)
	);
	return parts.join("");
};
// "Out of office" on every home screen of someone whose work can be delegated (reviewers, managers,
// quality and safety managers), so they need not open My Work to set it.
anant.ui.out_of_office_button = (page, refresh) => {
	if (!["DECIDE", "REVIEW", "MANAGE_QUALITY", "MANAGE_SAFETY"].some((k) => anant.can(k))) return;
	// The handler returns nothing on purpose: Frappe shows a page button as busy until a promise it
	// returns settles, and the dialog's promise only settles on Save, so closing the dialog would
	// leave the button spinning and unclickable.
	page.add_inner_button(__("Out of office"), () => {
		anant.dialogs.out_of_office().then(() => refresh());
	});
};
anant.ui.bind_delegation = ($el, refresh) =>
	$el.find("[data-end-delegation]").on("click", function () {
		const $b = $(this);
		frappe.confirm(__("End your out of office now?"), () =>
			anant.call("task.end_delegation", { name: $b.data("end-delegation") }, $b).then(() => refresh())
		);
	});

// Review levels: where a round is in the chain, and what each level did.
anant.ui.level_badge = (v) => {
	if (!v || !v.current_level) return "";
	const chain = (v.levels || []).map((l) => `${l.level}. ${l.workflow_state || l.label}${(l.roles || []).length ? ` (${l.roles.join(", ")})` : ""}`).join("  ·  ");
	const roles = (v.current_roles || []).join(", ");
	const text = v.multi_level
		? (roles ? __("Level {0} of {1}: {2} ({3})", [v.current_level, v.levels.length, v.current_state || v.current_label, roles])
			: __("Level {0} of {1}: {2}", [v.current_level, v.levels.length, v.current_label]))
		: (roles ? __("Waiting on {0}", [roles]) : "");
	return text ? `<span class="anant-badge anant-badge-level" title="${anant.esc(chain)}">${anant.esc(text)}</span>` : "";
};
// What a reviewer asked to change, for the task's own people (any review level).
anant.ui.feedback = (fb) => {
	if (!fb) return "";
	const who = fb.level_label ? `${anant.esc(fb.by_name)} (${anant.esc(fb.level_label)})` : anant.esc(fb.by_name);
	const title = fb.outcome === "Sent back" ? __("Sent back for changes by {0}", [who]) : __("{0} asked for changes", [who]);
	const next = fb.open && fb.outcome === "Recommended changes"
		? `<div class="small text-muted">${__("The review goes on to the next approver, who decides. You can start on the changes now.")}</div>` : "";
	return `<div class="anant-callout is-amber" role="status"><div class="anant-callout-title">${title}
		${fb.on ? `<span class="text-muted small"> · ${anant.ui.date(fb.on)}</span>` : ""}</div>
		<div>${fb.notes ? anant.esc(fb.notes) : __("No notes were given.")}</div>${next}</div>`;
};

anant.ui.review_steps = (steps) =>
	(steps || []).length
		? `<ol class="anant-level-steps">${steps
				.map((s) => `<li>${s.role ? `<span class="anant-role-badge">${anant.esc(__(s.role))}</span>` : ""}
				${s.level_label && s.level_label !== s.role ? `<span class="anant-level-name">${anant.esc(s.level_label)}</span>` : ""}
				${s.action ? `<span class="anant-item-meta">${anant.esc(__(s.action))}</span>` : ""}
				<span class="indicator-pill ${{ "Recommended approval": "blue", "Approved": "green", "Recommended changes": "orange", "Sent back": "orange", "Skipped": "gray" }[s.outcome] || "gray"}">${__(s.outcome)}</span>
				${s.outcome === "Skipped" ? "" : `<span class="anant-item-meta">${anant.esc(s.by_name || "")}${s.acting_for_name ? " " + __("(acting for {0})", [anant.esc(s.acting_for_name)]) : ""} · ${anant.ui.ago(s.on)}</span>`}
				${s.notes ? `<div class="anant-quote">${anant.esc(s.notes)}</div>` : ""}</li>`)
				.join("")}</ol>`
		: "";

anant.ui.rework_badge = (n) =>
	Number(n) > 0 ? `<span class="anant-badge anant-badge-rework" title="${__("Times sent back for amendment")}">${__("Rework {0}", [cint(n)])}</span>` : "";

anant.ui.blocked_badge = (blocked) => {
	if (!blocked || !blocked.length) return "";
	const names = blocked.map((b) => `${b.subject || b.task} (${b.task})`).join(", ");
	return `<span class="anant-badge anant-badge-blocked" title="${anant.esc(__("Waiting for: {0}", [names]))}">${
		blocked.length === 1 ? __("Blocked by 1 task") : __("Blocked by {0} tasks", [blocked.length])}</span>`;
};

// Printable certificate for a finished check (standard Print Format, so Print and PDF work as usual).
anant.ui.certificate_url = (c) => {
	const dt = c.doctype || (c.kind === "Safety" ? "Anant Safety Inspection" : "Anant Quality Inspection");
	return `/api/method/anant.api.task.check_certificate?doctype=${encodeURIComponent(dt)}&name=${encodeURIComponent(c.name)}`;
};

anant.ui.empty = (text, action_html = "") => `<div class="anant-empty">
	<div class="anant-empty-icon">${frappe.utils.icon("check", "lg")}</div>
	<div>${anant.esc(text)}</div>${action_html}</div>`;

anant.ui.loading = (rows = 3) =>
	`<div class="anant-loading" aria-busy="true">${'<div class="anant-skeleton"></div>'.repeat(rows)}</div>`;

anant.ui.error = (text) => `<div class="anant-error" role="alert">${frappe.utils.icon("circle-alert", "md")}
	<span>${anant.esc(text || __("Something went wrong. Try again."))}</span></div>`;

// Number cards. A card with a `key` is a button (data-card="<key>"): the screen decides what
// clicking it shows, usually the list below filtered to what the card counts.
anant.ui.cards = (items) =>
	`<div class="anant-number-cards">${items
		.map(
			(i) => `<div class="anant-number-card ${i.tone ? "tone-" + i.tone : ""} ${i.key ? "is-clickable" : ""}"
				${i.key ? `data-card="${anant.esc(i.key)}" role="button" tabindex="0" title="${anant.esc(__("Show these"))}"` : ""}>
				<div class="anant-number">${frappe.utils.escape_html(String(i.value ?? 0))}</div>
				<div class="anant-number-label">${anant.esc(i.label)}</div></div>`
		)
		.join("")}</div>`;

// Clicks (and Enter or Space) on clickable number cards inside $root.
anant.ui.bind_cards = ($root, on_card) => {
	$root.off("click.anant-cards keydown.anant-cards");
	$root.on("click.anant-cards", "[data-card]", function () {
		on_card(String($(this).data("card")));
	});
	$root.on("keydown.anant-cards", "[data-card]", function (e) {
		if (e.key === "Enter" || e.key === " ") {
			e.preventDefault();
			on_card(String($(this).data("card")));
		}
	});
};

// Only same-site paths and http(s) links become links; anything else (javascript:, data:) is dropped.
anant.ui.safe_url = (url) => {
	const u = String(url || "").trim();
	return /^(\/(?!\/)|https?:\/\/)/i.test(u) ? u : null;
};

// A list that scrolls inside its card instead of stretching the page.
anant.ui.scroll = (html, tall = false) =>
	`<div class="anant-scroll-body ${tall ? "anant-scroll-body--tall" : ""}">${html}</div>`;
anant.ui.table_wrap = (html) => `<div class="anant-table-wrap">${html}</div>`;

// Search box that filters the rows of a list as you type (matches task, subject and project).
anant.ui.search = (placeholder) =>
	`<div class="anant-search"><input type="search" class="form-control input-sm" data-anant-search
		placeholder="${anant.esc(placeholder || __("Search tasks"))}" aria-label="${anant.esc(placeholder || __("Search tasks"))}"></div>`;
anant.ui.matches = (row, q) => {
	if (!q) return true;
	const hay = [row.name, row.subject, row.task, row.task_subject, row.project, row.owner_name, row.from_name, row.to_name]
		.filter(Boolean).join(" ").toLowerCase();
	return q.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
};

anant.ui.section = (title, body, extra = "") => `<section class="anant-section">
	<div class="anant-section-head"><h3>${anant.esc(title)}</h3>${extra}</div>
	<div class="anant-section-body">${body}</div></section>`;

// Call a whitelisted method with a busy button and a friendly error.
anant.call = (method, args = {}, btn = null, type = "POST") => {
	const $btn = btn ? $(btn) : null;
	if ($btn) $btn.prop("disabled", true).addClass("anant-busy");
	return new Promise((resolve, reject) => {
		frappe.call({
			method: "anant.api." + method,
			args,
			type,
			callback: (r) => resolve(r && r.message),
			error: (r) => reject(r),
		});
	}).finally(() => {
		if ($btn) $btn.prop("disabled", false).removeClass("anant-busy");
	});
};
anant.get = (method, args = {}) => anant.call(method, args, null, "GET");

// Page shell: a full-width Frappe page. Navigation comes from the Anant sidebar, which the desk
// filters by permission, so each person only sees the screens their permissions allow.
anant.ui.page = (wrapper, title, opts = {}) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title, single_column: true });
	page.$body = $(`<div class="anant-page" id="anant-main"></div>`).appendTo(page.main);
	if (opts.refresh !== false) {
		page.set_secondary_action(__("Refresh"), () => opts.on_refresh && opts.on_refresh(), "refresh-cw");
	}
	return page;
};

// The step to show as the main button: the first one that moves the work forward.
anant.ui.forward_step = (transitions) =>
	(transitions || []).find((t) => !["Changes needed", "Cancelled"].includes(t.stage) && !t.needs_reason);

// Buttons for a task's workflow steps: the forward step as a button, the rest in a small menu.
anant.ui.task_actions = (t, opts = {}) => {
	const steps = t.transitions || [];
	const forward = anant.ui.forward_step(steps);
	const others = steps.filter((x) => x !== forward);
	const open = !["Done", "Cancelled"].includes(t.anant_stage);
	const parts = [];
	if (forward) {
		parts.push(`<button class="btn btn-xs btn-primary" data-step="${anant.esc(forward.action)}" data-task="${anant.esc(t.name)}"
			data-review="${forward.open_review ? 1 : 0}" data-reason="0">${anant.esc(__(forward.action))}</button>`);
	}
	const menu = others.map((x) => `<li><a class="dropdown-item" href="#" data-step="${anant.esc(x.action)}" data-task="${anant.esc(t.name)}"
		data-review="${x.open_review ? 1 : 0}" data-reason="${x.needs_reason ? 1 : 0}">${anant.esc(__(x.action))}</a></li>`);
	if (opts.help && open && anant.feature("enable_collaboration")) {
		menu.push(`<li><a class="dropdown-item" href="#" data-help="${anant.esc(t.name)}" data-share="${t.my_share || 0}">${__("Request collaboration")}</a></li>`);
	}
	if (opts.handover && open && anant.feature("enable_handover") && anant.can("HANDOVER")) {
		menu.push(`<li><a class="dropdown-item" href="#" data-handover="${anant.esc(t.name)}">${__("Hand over task")}</a></li>`);
	}
	if (menu.length) {
		parts.push(`<div class="dropdown anant-more">
			<button class="btn btn-xs btn-default" data-toggle="dropdown" data-bs-toggle="dropdown" aria-haspopup="true"
				aria-expanded="false" aria-label="${__("More steps for {0}", [anant.esc(t.subject || t.name)])}"><span aria-hidden="true">&#8943;</span></button>
			<ul class="dropdown-menu dropdown-menu-right dropdown-menu-end">${menu.join("")}</ul></div>`);
	}
	return parts.length ? `<div class="anant-row-actions">${parts.join("")}</div>` : `<div class="anant-row-actions"></div>`;
};

// Wire the step and help buttons drawn by task_actions inside $el; refresh() runs after a change.
anant.ui.bind_task_actions = ($el, refresh) => {
	$el.off("click.anant-steps").on("click.anant-steps", "[data-step]", function (e) {
		e.preventDefault();
		const $b = $(this);
		const task = $b.data("task");
		const action = String($b.data("step"));
		if (Number($b.data("reason"))) return anant.dialogs.request_amendment(task, action).then(refresh);
		if (Number($b.data("review"))) return anant.dialogs.submit_for_review(task, action).then(refresh);
		anant.call("task.move", { task, action }, $b.is("button") ? $b : null).then((r) => {
			frappe.show_alert({ message: __("{0}: done", [__(action)]), indicator: "green" });
			refresh(r);
		});
	});
	$el.off("click.anant-handover").on("click.anant-handover", "[data-handover]", function (e) {
		e.preventDefault();
		const task = $(this).data("handover");
		anant.get("task.panel", { task }).then((p) => anant.dialogs.hand_over(task, p.team)).then(refresh);
	});
	$el.off("click.anant-help").on("click.anant-help", "[data-help]", function (e) {
		e.preventDefault();
		anant.dialogs.ask_for_help($(this).data("help"), $(this).data("share")).then(refresh);
	});
};

// Refresh whichever Anant screen is showing (after the drawer changed something).
anant.ui.refresh_current = () => {
	const wrapper = frappe.container && frappe.container.page;
	const page = wrapper && wrapper.page;
	if (page && page.__anant_render) page.__anant_render();
};

// Task titles on Anant screens open the drawer. Modified clicks keep the browser's behaviour.
$(document).on("click.anant-drawer", "#anant-main a[data-anant-task], .anant-drawer a[data-anant-task]", function (e) {
	if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0 || !anant.drawer) return;
	e.preventDefault();
	anant.drawer.open($(this).data("anant-task"), { on_change: anant.ui.refresh_current });
});

// Render a list of task rows.
// The unfinished tasks a task waits for, and the unfinished ones waiting for it (the standard "Depends
// on"), as links under a task row. Long lists show the first two and a count.
anant.ui.dependency_line = (t) => {
	const list = (rows) => {
		const shown = rows.slice(0, 2).map((d) => anant.ui.task_link(d.task, d.subject)).join(", ");
		return rows.length > 2 ? __("{0} and {1} more", [shown, rows.length - 2]) : shown;
	};
	const parts = [];
	if ((t.blocked_by || []).length) parts.push(`<span class="anant-dep is-waiting">${__("Waits for {0}", [list(t.blocked_by)])}</span>`);
	if ((t.needed_by || []).length) parts.push(`<span class="anant-dep">${__("Needed by {0}", [list(t.needed_by)])}</span>`);
	return parts.length ? `<div class="anant-row-deps">${parts.join(" · ")}</div>` : "";
};

// Every task a task depends on and every task that depends on it, with their states, for the
// drawer and the task form panel.
anant.ui.dependency_list = (d) => {
	const row = (x) => `<li>${anant.ui.task_link(x.task, x.subject)} <span class="indicator-pill ${x.done ? "green" : "orange"} anant-pill">${anant.esc(__(x.state || x.stage || ""))}</span></li>`;
	const block = (title, rows) => rows.length
		? `<div class="anant-deps-block"><div class="anant-deps-title">${title}</div><ul class="anant-deps">${rows.map(row).join("")}</ul></div>`
		: "";
	return block(__("Waits for"), d.waits_for || []) + block(__("Needed by"), d.needed_by || []);
};

anant.ui.task_rows = (tasks, opts = {}) => {
	if (!tasks || !tasks.length) return anant.ui.empty(opts.empty || __("Nothing in this stage right now."));
	return `<div class="anant-rows">${tasks
		.map(
			(t) => `<div class="anant-row ${opts.actions ? "has-actions" : ""} ${opts.select ? "has-select" : ""}">
			${opts.select ? `<div class="anant-row-select"><input type="checkbox" data-select-task="${anant.esc(t.name)}"
				aria-label="${anant.esc(__("Select {0}", [t.subject || t.name]))}" ${(opts.selected || new Set()).has(t.name) ? "checked" : ""}></div>` : ""}
			<div class="anant-row-main">
				${anant.ui.task_link(t.name, t.subject)}
				<div class="anant-row-sub">${anant.esc(t.project || "")}${
				t.workflow_state && t.workflow_state !== (t.display_state || "") && !opts.states ? " · " + anant.esc(t.workflow_state) : ""
			} ${anant.ui.rework_badge(t.anant_rework_count)}</div>
				${anant.ui.dependency_line(t)}
			</div>
			${opts.owner ? `<div class="anant-row-person">${anant.ui.avatar(t.owner_user)} ${anant.esc(t.owner_name || "")}</div>` : ""}
			${opts.share ? `<div class="anant-row-share">${anant.esc(__(t.my_role || ""))} · ${t.my_share || 0}%</div>` : ""}
			<div class="anant-row-due ${t.overdue ? "is-late" : ""}">${
				t.exp_end_date ? (t.overdue ? __("Late") + " · " : "") + anant.ui.date(t.exp_end_date) : ""
			}</div>
			<div class="anant-row-stage">${opts.states ? anant.ui.state_pill(t.display_state || t.anant_stage, opts.states) : anant.ui.pill(t.anant_stage)}</div>
			${opts.actions ? anant.ui.task_actions(t, opts) : ""}
		</div>`
		)
		.join("")}</div>`;
};

// Groups of tasks for the tabs, from the workflow's own states. By state: one tab per state that has
// tasks, in the order work moves through the workflow, with every finished (done or cancelled)
// state in one "Finished" tab at the end. By meaning: at most five tabs (To do, Working, Review,
// Changes needed, Finished), whatever the workflow calls its states.
anant.ui.MEANING_GROUPS = [
	{ key: "To do", meanings: ["To do"], css: "color-gray" },
	{ key: "Working", meanings: ["Working"], css: "color-blue" },
	{ key: "Review", meanings: ["Review", "Final decision", "Inspections"], css: "color-purple" },
	{ key: "Changes needed", meanings: ["Changes needed"], css: "color-orange" },
];
anant.ui.ALL_ACTIVE = "__all";
anant.ui.task_groups = (by_state, states, mode, all_active = false) => {
	const meta = (name) => anant.ui.state_meta(name, states);
	const finished = (m) => m && (m.is_closed || m.is_cancelled);
	const ordered = Object.keys(by_state).sort((a, b) => {
		const ma = meta(a), mb = meta(b);
		return (ma ? ma.flow_index ?? 0 : 999) - (mb ? mb.flow_index ?? 0 : 999);
	});
	const done = { key: "__finished", label: __("Finished"), css: "color-green", rows: [] };
	let groups;
	if (mode === "meaning") {
		groups = anant.ui.MEANING_GROUPS.map((g) => ({ key: "__m_" + g.key, label: __(g.key), css: g.css, rows: [] }));
		const other = { key: "__m_other", label: __("Other"), css: "color-gray", rows: [] };
		ordered.forEach((name) => {
			const m = meta(name);
			const rows = by_state[name] || [];
			if (finished(m)) return done.rows.push(...rows);
			const i = anant.ui.MEANING_GROUPS.findIndex((g) => m && g.meanings.includes(m.meaning));
			(i >= 0 ? groups[i] : other).rows.push(...rows);
		});
		groups.push(other);
	} else {
		groups = [];
		ordered.forEach((name) => {
			const m = meta(name);
			const rows = by_state[name] || [];
			if (finished(m)) return done.rows.push(...rows);
			groups.push({ key: name, label: __(name), css: "color-" + ((m && m.color) || "gray"), rows });
		});
	}
	groups.push(done);
	if (all_active) {
		// every task not finished, so the list matches an "active tasks" count
		const rows = groups.filter((g) => g !== done).flatMap((g) => g.rows);
		groups.unshift({ key: anant.ui.ALL_ACTIVE, label: __("All active"), css: "color-blue", rows });
	}
	return groups.filter((g) => g.rows.length || g.key === anant.ui.ALL_ACTIVE);
};

// Stage tabs with counts, an optional search box above, and a list that scrolls inside the card.
// With opts.states (the workflow's own states) the tabs follow the workflow (see task_groups) and
// a switch picks grouping by state or by meaning; the choice is remembered in this browser.
anant.ui.stage_tabs = ($el, by_stage, render_list, opts = {}) => {
	const PREF = "anant:group_tasks_by";
	let mode = "state";
	try {
		mode = window.localStorage.getItem(PREF) === "meaning" ? "meaning" : "state";
	} catch (e) {
		mode = "state";
	}
	let groups = [];
	let active = opts.active || null;
	// the search survives a redraw after an action on this page (cleared on reload)
	const search_key = opts.search_key || window.location.pathname;
	anant.ui._searches = anant.ui._searches || {};
	let query = anant.ui._searches[search_key] || "";
	let filter = null; // {label, test}: set by a number card, shown as a chip above the list
	const build = () => {
		groups = opts.states
			? anant.ui.task_groups(by_stage, opts.states, mode, !!opts.all_active)
			: anant.STAGES.filter((s) => by_stage[s.key] !== undefined).map((s) => ({ key: s.key, label: __(s.key), css: s.css, rows: by_stage[s.key] || [] }));
		if (!groups.some((g) => g.key === active)) active = groups.length ? groups[0].key : null;
	};
	const group = (key) => groups.find((g) => g.key === key);
	const rows_for = (key) =>
		((group(key) || {}).rows || []).filter((r) => anant.ui.matches(r, query) && (!filter || filter.test(r)));
	const draw_list = () => {
		const chip = filter
			? `<div class="anant-filter-chip">${__("Showing: {0}", [anant.esc(filter.label)])}
				<button class="btn btn-xs btn-link" data-clear-filter aria-label="${__("Show all")}">&times;</button></div>`
			: "";
		$el.find(".anant-tab-panel").html(chip + anant.ui.scroll(render_list(active ? rows_for(active) : []), true));
	};
	const draw_tabs = () =>
		$el.find(".anant-tabs").html(groups
			.map(
				(g) => `<button role="tab" class="anant-tab ${g.key === active ? "active" : ""}" data-stage="${anant.esc(g.key)}"
				aria-selected="${g.key === active}"><span class="anant-dot is-${anant.esc(g.css)}"></span>${anant.esc(g.label)}
				<span class="anant-count">${rows_for(g.key).length}</span></button>`
			)
			.join(""));
	const toggle = opts.states
		? `<div class="anant-group-toggle" role="group" aria-label="${__("Group tasks")}">
			<span class="text-muted small">${__("Group by")}</span>
			<button class="btn btn-xs ${mode === "state" ? "btn-primary" : "btn-default"}" data-group-by="state">${__("State")}</button>
			<button class="btn btn-xs ${mode === "meaning" ? "btn-primary" : "btn-default"}" data-group-by="meaning">${__("Meaning")}</button></div>`
		: "";
	$el.html(`<div class="anant-list-head"><div class="anant-list-tools">${opts.search !== false ? anant.ui.search(opts.search_label) : ""}${toggle}</div>
		<div class="anant-tabs" role="tablist"></div></div><div class="anant-tab-panel" role="tabpanel"></div>`);
	$el.off("click.anant-stage-tabs").on("click.anant-stage-tabs", ".anant-tab", function () {
		active = String($(this).data("stage"));
		draw_tabs();
		draw_list();
	});
	$el.on("click.anant-stage-tabs", "[data-group-by]", function () {
		mode = String($(this).data("group-by"));
		try {
			window.localStorage.setItem(PREF, mode);
		} catch (e) {
			// storage can be off in some browsers: the choice then lasts until the page reloads
		}
		$el.find("[data-group-by]").each(function () {
			$(this).toggleClass("btn-primary", $(this).data("group-by") === mode).toggleClass("btn-default", $(this).data("group-by") !== mode);
		});
		active = null;
		build();
		draw_tabs();
		draw_list();
	});
	$el.find("[data-anant-search]").val(query).on("input", frappe.utils.debounce(function () {
		query = $(this).val() || "";
		anant.ui._searches[search_key] = query;
		draw_tabs();
		draw_list();
	}, 200));
	$el.on("click.anant-stage-tabs", "[data-clear-filter]", () => {
		filter = null;
		draw_tabs();
		draw_list();
	});
	build();
	draw_tabs();
	draw_list();
	// for number cards: open a tab, optionally narrowed to the rows a card counts
	return {
		show(key, label = null, test = null) {
			if (groups.some((g) => g.key === key)) active = key;
			filter = test ? { label, test } : null;
			draw_tabs();
			draw_list();
			$el[0].scrollIntoView({ behavior: "smooth", block: "start" });
		},
	};
};

// Shared screen loader: shows a skeleton, then the body or an error.
// A list shows open tasks a page at a time. When there are more, say so and offer "Show more";
// on_more gets the next page size. Counts on the cards cover the tasks shown.
anant.ui.more_note = ($el, d, on_more) => {
	if (!d.more) return;
	const $note = $(`<div class="anant-banner" role="status">${__("Showing the newest {0} open tasks. Pick a project or person to narrow the list, or show more.", [d.open_limit])}
		<button class="btn btn-xs btn-default" data-show-more>${__("Show more")}</button></div>`);
	$note.find("[data-show-more]").on("click", () => on_more(d.open_limit + 500));
	$el.prepend($note);
};

anant.ui.load = (page, method, args, render) => {
	page.$body.html(anant.ui.loading(4));
	return anant
		.get(method, args)
		.then((data) => render(data))
		.catch((e) => {
			console.error(e);
			page.$body.html(anant.ui.error());
		});
};

// Send people to their home screen.
anant.go_home = () => {
	const b = anant.boot();
	if (b.home) return frappe.set_route(b.home);
	frappe.msgprint(__("You have no Anant permissions yet. Ask your Anant administrator."));
};

// Register an Anant desk page. build(page) draws the screen and returns a render function,
// which runs on load and again each time the person comes back to the page.
// Anant's request records are read-only in Desk: answering and deciding happen on Anant's screens.
// Someone who opens one here (from a list, an email or an older notification) gets a button to the
// place to act on it. Called from each request doctype's form script.
anant.ui.request_buttons = (frm, waiting_on_me) => {
	if (frm.doc.task) {
		frm.add_custom_button(__("Open task"), () => frappe.set_route("Form", "Task", frm.doc.task));
	}
	const name = encodeURIComponent(frm.doc.name);
	if (waiting_on_me) {
		frm.set_intro(__("This request is waiting for your answer."), "blue");
		frm.add_custom_button(__("Answer"), () =>
			frappe.router.push_state(`/desk/anant-my-work?answer=${encodeURIComponent(frm.doctype)}&name=${name}`)
		).addClass("btn-primary");
	} else if (frm.doc.status === "Waiting for approval") {
		frm.set_intro(__("This request is waiting for a manager's decision on the Approvals screen."), "orange");
		frm.add_custom_button(__("Open in Approvals"), () => frappe.router.push_state(`/desk/anant-approvals?open=${name}`));
	}
};

// A notification can link to a page with what to open (for example ?answer=…&name=…). Read those
// once and take them off the address, so a refresh or coming back does not open the dialog again.
anant.ui.take_params = (...keys) => {
	const params = frappe.utils.get_query_params();
	const out = {};
	keys.forEach((k) => { if (params[k]) out[k] = params[k]; });
	if (Object.keys(out).length) {
		const url = new URL(window.location.href);
		keys.forEach((k) => url.searchParams.delete(k));
		window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
		if (frappe.route_options) keys.forEach((k) => delete frappe.route_options[k]);
	}
	return out;
};

// A screen someone opens without the permission behind it (an old link, a bookmark) says so in plain
// words, instead of failing on its first data call.
anant.ui.missing_access = (name) => {
	const screen = anant.SCREENS.find((s) => s.route === name);
	if (!screen || screen.access.some((d) => anant.can(d))) return null;
	return screen.access.map((d) => anant.ACCESS_LABELS[d] || d);
};

// opts.needs: script bundles only this page uses (inspections), loaded when it opens, so
// they are not parsed on every Desk page for everyone.
anant.ui.register = (name, title, build, opts = {}) => {
	frappe.pages[name].on_page_load = function (wrapper) {
		let render = () => {};
		const page = anant.ui.page(wrapper, title, { on_refresh: () => render() });
		const screen = anant.SCREENS.find((s) => s.route === name);
		if (screen && screen.feature && !anant.feature(screen.feature)) {
			page.$body.html(anant.ui.empty(
				__("{0} is switched off. An Anant administrator can turn it on in Anant Settings > Features.", [screen.feature_label || title])
			));
			return;
		}
		const missing = anant.ui.missing_access(name);
		if (missing) {
			page.$body.html(anant.ui.empty(
				__("{0} needs one of these permissions: {1}. Ask your administrator to give one of them to one of your roles in Role Permission Manager.",
					[title, missing.join(", ")])
			));
			return;
		}
		const start = () => {
			render = build(page);
			page.__anant_render = render;
			render();
		};
		if ((opts.needs || []).length) {
			page.$body.html(anant.ui.loading(3));
			frappe.require(opts.needs, start);
		} else start();
	};
	frappe.pages[name].on_page_show = function (wrapper) {
		const page = wrapper.page;
		if (!page || !page.__anant_render) return;
		if (page.__anant_shown) page.__anant_render();
		page.__anant_shown = true;
	};
};
