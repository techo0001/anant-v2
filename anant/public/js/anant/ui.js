// Anant shared UI: stage pills and track, page shell with duty-based sidebar, states and helpers.
// Uses Frappe's own controls, indicator colours and dialogs so Anant looks like the rest of ERPNext.

frappe.provide("anant.ui");

anant.STAGES = [
	{ key: "Not started", color: "gray", css: "ns" },
	{ key: "In progress", color: "blue", css: "ip" },
	{ key: "In review", color: "purple", css: "ir" },
	{ key: "Changes needed", color: "orange", css: "cn" },
	{ key: "Done", color: "green", css: "dn" },
	{ key: "Cancelled", color: "light-gray", css: "cx" },
];

anant.DUTY = {
	SETUP: "Manage Anant setup",
	DECIDE: "Decide on reviews and approve requests",
	REVIEW: "Review submitted work",
	QUALITY: "Carry out quality checks",
	SAFETY: "Carry out safety checks",
	WORK: "Work on tasks",
	REPORTS: "View reports",
};

// Screens in sidebar order, with the duties that show them.
anant.SCREENS = [
	{ route: "anant-my-work", label: __("My Work"), icon: "house", duties: ["WORK"] },
	{ route: "anant-team-board", label: __("Team Board"), icon: "layout-dashboard", duties: ["DECIDE"] },
	{ route: "anant-approvals", label: __("Approvals"), icon: "inbox", duties: ["DECIDE"] },
	{ route: "anant-review-queue", label: __("Review Queue"), icon: "clipboard-check", duties: ["REVIEW", "DECIDE"] },
	{ route: "anant-quality-checks", label: __("Quality checks"), icon: "badge-check", duties: ["QUALITY", "DECIDE"] },
	{ route: "anant-safety-checks", label: __("Safety checks"), icon: "shield-check", duties: ["SAFETY", "DECIDE"] },
	{ route: "anant-reports", label: __("Reports"), icon: "chart-column", duties: ["REPORTS", "DECIDE"] },
	{ route: "anant-setup", label: __("Anant Setup"), icon: "settings", duties: ["SETUP"] },
];

anant.boot = () => frappe.boot.anant || { duties: [], features: {} };
anant.has_duty = (key) => (anant.boot().duties || []).includes(anant.DUTY[key] || key);
anant.feature = (key) => !!(anant.boot().features || {})[key];

anant.esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

anant.ui.stage = (key) => anant.STAGES.find((s) => s.key === key) || anant.STAGES[0];

anant.ui.pill = (stage) => {
	const s = anant.ui.stage(stage);
	return `<span class="indicator-pill ${s.color} anant-pill">${__(s.key)}</span>`;
};

// The six-stage track: the one visual device repeated on every screen.
anant.ui.track = (current, opts = {}) => {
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

anant.ui.task_link = (name, subject) =>
	`<a href="/app/task/${encodeURIComponent(name)}" class="anant-task-link">${anant.esc(subject || name)}</a>`;

anant.ui.empty = (text, action_html = "") => `<div class="anant-empty">
	<div class="anant-empty-icon">${frappe.utils.icon("check", "lg")}</div>
	<div>${anant.esc(text)}</div>${action_html}</div>`;

anant.ui.loading = (rows = 3) =>
	`<div class="anant-loading" aria-busy="true">${'<div class="anant-skeleton"></div>'.repeat(rows)}</div>`;

anant.ui.error = (text) => `<div class="anant-error" role="alert">${frappe.utils.icon("circle-alert", "md")}
	<span>${anant.esc(text || __("Something went wrong. Try again."))}</span></div>`;

anant.ui.cards = (items) =>
	`<div class="anant-number-cards">${items
		.map(
			(i) => `<div class="anant-number-card ${i.tone ? "tone-" + i.tone : ""}">
				<div class="anant-number">${frappe.utils.escape_html(String(i.value ?? 0))}</div>
				<div class="anant-number-label">${anant.esc(i.label)}</div></div>`
		)
		.join("")}</div>`;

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

// Page shell: a full-width Frappe page. Navigation comes from the Anant sidebar, which ERPNext
// filters by page permission, so each person only sees the screens their duties allow.
anant.ui.page = (wrapper, title, opts = {}) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title, single_column: true });
	page.$body = $(`<div class="anant-page" id="anant-main"></div>`).appendTo(page.main);
	if (opts.refresh !== false) {
		page.set_secondary_action(__("Refresh"), () => opts.on_refresh && opts.on_refresh(), "refresh-cw");
	}
	return page;
};

// Render a list of task rows.
anant.ui.task_rows = (tasks, opts = {}) => {
	if (!tasks || !tasks.length) return anant.ui.empty(opts.empty || __("Nothing in this stage right now."));
	return `<div class="anant-rows">${tasks
		.map(
			(t) => `<div class="anant-row">
			<div class="anant-row-main">
				${anant.ui.task_link(t.name, t.subject)}
				<div class="anant-row-sub">${anant.esc(t.project || "")}${
				t.workflow_state ? " · " + anant.esc(t.workflow_state) : ""
			}</div>
			</div>
			${opts.owner ? `<div class="anant-row-person">${anant.ui.avatar(t.owner_user)} ${anant.esc(t.owner_name || "")}</div>` : ""}
			${opts.share ? `<div class="anant-row-share">${anant.esc(t.my_role || "")} · ${t.my_share || 0}%</div>` : ""}
			<div class="anant-row-due ${t.overdue ? "is-late" : ""}">${
				t.exp_end_date ? (t.overdue ? __("Late") + " · " : "") + anant.ui.date(t.exp_end_date) : ""
			}</div>
			<div class="anant-row-stage">${anant.ui.pill(t.anant_stage)}</div>
		</div>`
		)
		.join("")}</div>`;
};

// Stage tabs: one tab per stage with counts.
anant.ui.stage_tabs = ($el, by_stage, render_list, opts = {}) => {
	const stages = anant.STAGES.filter((s) => by_stage[s.key] !== undefined);
	let active = opts.active || (stages.find((s) => (by_stage[s.key] || []).length) || stages[0]).key;
	const draw = () => {
		$el.html(`<div class="anant-tabs" role="tablist">${stages
			.map(
				(s) => `<button role="tab" class="anant-tab ${s.key === active ? "active" : ""}" data-stage="${s.key}"
				aria-selected="${s.key === active}"><span class="anant-dot is-${s.css}"></span>${__(s.key)}
				<span class="anant-count">${(by_stage[s.key] || []).length}</span></button>`
			)
			.join("")}</div><div class="anant-tab-panel" role="tabpanel">${render_list(by_stage[active] || [])}</div>`);
		$el.find(".anant-tab").on("click", function () {
			active = $(this).data("stage");
			draw();
		});
	};
	draw();
};

// Shared screen loader: shows a skeleton, then the body or an error.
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

// Send people to the setup wizard on first visit, otherwise to their home screen.
anant.go_home = () => {
	const b = anant.boot();
	if (!b.setup_complete && anant.has_duty("SETUP")) return frappe.set_route("anant-setup-wizard");
	if (b.home) return frappe.set_route(b.home);
	frappe.msgprint(__("You have no Anant duties yet. Ask your Anant administrator."));
};

// Register an Anant desk page. build(page) draws the screen and returns a render function,
// which runs on load and again each time the person comes back to the page.
anant.ui.register = (name, title, build) => {
	frappe.pages[name].on_page_load = function (wrapper) {
		let render = () => {};
		const page = anant.ui.page(wrapper, title, { on_refresh: () => render() });
		render = build(page);
		page.__anant_render = render;
		render();
	};
	frappe.pages[name].on_page_show = function (wrapper) {
		const page = wrapper.page;
		if (!page || !page.__anant_render) return;
		if (page.__anant_shown) page.__anant_render();
		page.__anant_shown = true;
	};
};
