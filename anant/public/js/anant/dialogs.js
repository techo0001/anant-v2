// Anant dialogs: standard Frappe dialogs with plain words. Each returns a promise that resolves after
// the server accepted the request, so callers can refresh.

frappe.provide("anant.dialogs");

anant.dialogs._run = (title, fields, primary, method, build_args, opts = {}) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title,
			fields,
			size: opts.size || "small",
			primary_action_label: primary,
			primary_action(values) {
				const send = () => {
					const $btn = d.get_primary_btn();
					anant
						.call(method, build_args(values), $btn)
						.then((r) => {
							d.hide();
							frappe.show_alert({ message: opts.done || __("Saved"), indicator: "green" });
							resolve(r);
						})
						.catch(() => {});
				};
				// opts.confirm(values) returns (or resolves to) a message to confirm first, or nothing
				Promise.resolve(opts.confirm ? opts.confirm(values) : null).then((question) => {
					if (question) frappe.confirm(question, send);
					else send();
				});
			},
		});
		if (opts.intro) d.$body.prepend(`<p class="text-muted anant-dialog-intro">${opts.intro}</p>`);
		d.show();
		if (opts.on_show) opts.on_show(d);
	});

// The task's deadline extension rule (if any) shapes the dialog: what it allows and asks for is
// said up front, and evidence becomes required when the rule says so.
anant.dialogs.ask_for_time = (task, current_end) =>
	anant.get("task.extension_rule", { task }).then((rule) => {
		const limits = [];
		if (rule) {
			if (rule.max_days) limits.push(__("maximum {0} days", [rule.max_days]));
			if (rule.max_extensions) limits.push(__("{0} of {1} extensions used", [rule.extensions_used, rule.max_extensions]));
			if (rule.min_days_before_due) limits.push(__("minimum notice of {0} days before the due date", [rule.min_days_before_due]));
			if (rule.owner_only) limits.push(__("restricted to the Task Owner"));
		}
		const after = rule && rule.refers ? __("Requests exceeding a limit are referred to a higher approver.") : "";
		const rule_note = rule && limits.length
			? `<p class="text-muted small">${anant.esc(__("Limits: {0}.", [limits.join(" · ")]))} ${anant.esc(after)}</p>`
			: "";
		const update_impact = (dialog) => {
			const val = dialog.get_value("new_end_date");
			const $box = dialog.get_field("impact_note").$wrapper;
			if (!val || !current_end || val <= current_end) {
				$box.empty();
				return;
			}
			anant.get("task.extension_impact", { task, new_end_date: val }).then((res) => {
				if (!res || !res.affected_count) {
					$box.empty();
					return;
				}
				$box.html(`<div class="alert alert-warning small" style="margin:6px 0 10px;">${anant.esc(anant.cascade_text(res))}</div>`);
			});
		};
		return anant.dialogs._run(
			__("Deadline Extension"),
			[
				...(rule_note ? [{ fieldtype: "HTML", fieldname: "rule_note", options: rule_note }] : []),
				{ fieldtype: "Date", fieldname: "new_end_date", label: __("Proposed Due Date"), reqd: 1,
					description: current_end ? __("Current due date: {0}", [anant.ui.date(current_end)]) : "" },
				{ fieldtype: "HTML", fieldname: "impact_note", options: "" },
				{ fieldtype: "Small Text", fieldname: "reason", label: __("Justification"), reqd: 1 },
				{ fieldtype: "Attach", fieldname: "evidence", label: __("Supporting Evidence"), reqd: rule && rule.evidence_required ? 1 : 0,
					description: __("Attach supporting documents such as delivery notes or photographs.") },
			],
			__("Submit Request"),
			"task.ask_for_time",
			(v) => ({ task, new_end_date: v.new_end_date, reason: v.reason, evidence: v.evidence }),
			{ done: __("Request submitted"),
				intro: __("The project manager reviews the request and confirms the number of days granted. Additional approval levels may apply."),
				on_show(d) {
					const f = d.get_field("new_end_date");
					if (f && f.$input) f.$input.on("change", () => update_impact(d));
					if (f && f.df) f.df.onchange = () => update_impact(d);
				} }
		);
	});

// Hand over a task (project managers only): from its owner (or another of its users) to someone
// new. The new owner accepts and that completes it: the manager starting it is the approval.
anant.dialogs.hand_over = (task, team = []) => {
	const owner = (team.find((m) => m.member_role === "Owner") || {}).user;
	const files = [];
	let d;
	const draw_files = () => {
		const $w = d.get_field("files_html").$wrapper;
		$w.html(`<div class="anant-handover-files">${files.length
			? `<ul class="list-unstyled">${files.map((f, i) => `<li>${anant.esc(f.file_name)}
				<button class="btn btn-xs btn-link" data-remove="${i}" aria-label="${__("Remove {0}", [anant.esc(f.file_name)])}">${__("Remove")}</button></li>`).join("")}</ul>`
			: `<p class="text-muted small">${__("No documents attached.")}</p>`}
			<button class="btn btn-xs btn-default" data-add-files>${__("Attach Documents")}</button></div>`);
		$w.find("[data-remove]").on("click", function (e) {
			e.preventDefault();
			files.splice(Number($(this).data("remove")), 1);
			draw_files();
		});
		$w.find("[data-add-files]").on("click", (e) => {
			e.preventDefault();
			new frappe.ui.FileUploader({
				allow_multiple: true,
				make_attachments_public: false,
				on_success: (f) => {
					if (f && f.file_url) files.push({ file_url: f.file_url, file_name: f.file_name || f.file_url });
					draw_files();
				},
			});
		});
	};
	const p = anant.dialogs._run(
		__("Task Handover"),
		[
			{ fieldtype: "Select", fieldname: "from_user", label: __("Transfer From"), reqd: 1,
				options: team.map((m) => ({ value: m.user, label: `${m.name || m.user} (${__(m.member_role)})` })),
				default: owner },
			{ fieldtype: "Link", fieldname: "to_user", label: __("New Task Owner"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason for Handover"), reqd: 1 },
			{ fieldtype: "Text", fieldname: "instructions", label: __("Handover Instructions"),
				description: __("Current status, pending work and key contacts.") },
			{ fieldtype: "HTML", fieldname: "files_html", label: __("Supporting Documents") },
		],
		__("Submit Handover"),
		"task.hand_over",
		(v) => ({ task, handover_type: "Hand over", from_user: v.from_user, to_user: v.to_user, reason: v.reason,
			instructions: v.instructions, files: files.map((f) => f.file_url) }),
		{ done: __("Handover submitted"), size: "large",
			intro: __("The handover is completed once the new Task Owner reviews the instructions and accepts. No further approval is required."),
			on_show: (dlg) => { d = dlg; draw_files(); } }
	);
	return p;
};

// Leave this task: the person leaving gives a reason and ticks the exit checklist. A project
// manager approves, and picks the new owner when the person leaving owns the task.
anant.dialogs.leave = (task, checklist) => {
	const fields = [{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason for Exit"), reqd: 1 }];
	if ((checklist || []).length) fields.push({ fieldtype: "Section Break", label: __("Exit Checklist") });
	(checklist || []).forEach((item, i) => fields.push({ fieldtype: "Check", fieldname: "c" + i, label: item }));
	return anant.dialogs._run(
		__("Exit Task"),
		fields,
		__("Submit Request"),
		"task.hand_over",
		(v) => ({
			task,
			handover_type: "Leave this task",
			reason: v.reason,
			checklist: (checklist || []).map((item, i) => ({ item, done: v["c" + i] ? 1 : 0 })),
		}),
		{ done: __("Request submitted"),
			intro: __("The request is submitted to a project manager for approval. If you are the Task Owner, the project manager also assigns a new owner.") }
	);
};

// What the reason box is called for a step that sends work back: a rejection is not an amendment.
anant.dialogs.reason_label = (action) => {
	const a = String(action || "").toLowerCase();
	if (/reject|declin|disapprov|not approv/.test(a)) return __("Reason for Rejection");
	if (!a || /amend|change|rework|revis|send back|sent back|return|redo|fix/.test(a)) return __("Reason for Amendment");
	return __("Reason for '{0}'", [__(action)]);
};

// Sending work back always needs a reason. It is saved as the task's Amendment Remarks.
anant.dialogs.request_amendment = (task, action) =>
	anant.dialogs._run(
		__(action || "Send back"),
		[{ fieldtype: "Small Text", fieldname: "notes", label: anant.dialogs.reason_label(action), reqd: 1,
			description: __("Recorded on the task as Amendment Remarks and visible to all assigned users.") }],
		__(action || "Send back"),
		"task.move",
		(v) => ({ task, action, notes: v.notes }),
		{ done: action ? __("{0}: completed", [__(action)]) : __("Returned for Amendment") }
	);

// Run one workflow step from any screen: the right dialog for steps that need words.
// A workflow step at a review level (for example Recommend Approval, or Request Amendment).
// Steps that send work back need the reason; the others take optional notes.
anant.dialogs.level_action = (round_name, step, roles = []) =>
	anant.dialogs._run(
		__(step.action),
		[{ fieldtype: "Small Text", fieldname: "notes", reqd: step.needs_reason ? 1 : 0,
			label: step.needs_reason ? anant.dialogs.reason_label(step.action) : step.next_state ? __("Remarks for {0}", [step.next_state]) : __("Remarks") }],
		__(step.action),
		"task.review_action",
		(v) => ({ round_name, action: step.action, notes: v.notes }),
		{ done: __("{0}: completed", [__(step.action)]),
			intro: [
				(roles || []).length ? __("Acting as {0}.", [anant.esc(roles.join(", "))]) : "",
				step.next_state ? __("The task will move to {0}.", [anant.esc(step.next_state)]) : "",
			].filter(Boolean).join(" ") }
	);

anant.dialogs.run_step = (task, step) => {
	if (step.needs_reason) return anant.dialogs.request_amendment(task, step.action);
	if (step.open_review) return anant.dialogs.submit_for_review(task, step.action);
	return anant.call("task.move", { task, action: step.action }).then((r) => {
		frappe.show_alert({ message: __("{0}: completed", [__(step.action)]), indicator: "green" });
		return r;
	});
};

anant.dialogs.postpone_check = (doctype, name) =>
	anant.dialogs._run(
		__("Postpone Inspection"),
		[
			{ fieldtype: "Date", fieldname: "until", label: __("Revised Date"), reqd: 1 },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason for Postponement"), reqd: 1 },
		],
		__("Postpone"),
		"task.postpone_check",
		(v) => ({ doctype, name, ...v }),
		{ done: __("Inspection postponed"), intro: __("The inspection must still be completed before the task can be closed.") }
	);

anant.dialogs.waive_check = (doctype, name) =>
	anant.dialogs._run(
		__("Waive Inspection"),
		[{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason for Waiver"), reqd: 1 }],
		__("Waive"),
		"task.waive_check",
		(v) => ({ doctype, name, ...v }),
		{ done: __("Inspection waived"), intro: __("A waived inspection no longer prevents task completion. The reason is recorded in the task activity log.") }
	);

// Out of office: name someone to review, approve and decide in your place.
anant.dialogs.out_of_office = () =>
	anant.dialogs._run(
		__("Out of Office"),
		[
			{ fieldtype: "Link", fieldname: "to_user", label: __("Delegate To"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Date", fieldname: "from_date", label: __("From"), reqd: 1, default: frappe.datetime.get_today() },
			{ fieldtype: "Date", fieldname: "to_date", label: __("To"), reqd: 1 },
			{ fieldtype: "Link", fieldname: "company", label: __("Company"), options: "Company",
				description: __("Leave blank to apply to all companies.") },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason") },
		],
		__("Save"),
		"task.set_delegation",
		(v) => v,
		{ done: __("Saved"), intro: __("The delegate can act on your reviews and approvals for this period. Each action is logged under the delegate's name on your behalf. Tasks assigned to you or the delegate are excluded.") }
	);

// Ask someone to join a task. Opened from a task, `task` is set; from a screen (My Work, Team
// Board, Approvals) it is left out and the dialog starts with a task picker.
anant.dialogs.ask_for_help = (task, my_share, opts = {}) => {
	const fields = [];
	if (!task) {
		fields.push({ fieldtype: "Link", fieldname: "task", label: __("Task"), options: "Task", reqd: 1,
			get_query: () => ({ filters: { status: ["not in", ["Completed", "Cancelled", "Template"]] } }) });
	}
	fields.push(
		{ fieldtype: "Link", fieldname: "ask_user", label: __("Collaborator"), options: "User", reqd: 1,
			get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
		{ fieldtype: "Link", fieldname: "department", label: __("Department"), options: "Department" },
		{ fieldtype: "Small Text", fieldname: "reason", label: __("Scope of Collaboration"), reqd: 1 },
		{ fieldtype: "Percent", fieldname: "share_offered", label: __("Work Share Offered (%)"), default: 0,
			description: task
				? __("Deducted from your work share ({0}%) on acceptance.", [my_share || 0])
				: __("Deducted from your work share on acceptance, or from the Task Owner's share if you are not assigned to the task.") }
	);
	return anant.dialogs._run(
		__("Request Collaboration"),
		fields,
		__("Submit Request"),
		"task.ask_for_help",
		(v) => ({ ...v, task: task || v.task }),
		{ done: __("Collaboration request submitted"),
			intro: __("On acceptance, the collaborator is assigned to the task and work shares are adjusted. Collaborators without access to the project require manager approval."),
			confirm: (v) => anant.dialogs.share_question(v, task ? my_share : null) }
	);
};

// Said before a collaboration request that gives away a share of the work, so nobody hands over
// their share by accident. `mine` is the asker's own share when known (opened from a task).
anant.dialogs.share_question = async (v, mine) => {
	const offered = Number(v.share_offered) || 0;
	if (offered <= 0) return null;
	let name = v.ask_user;
	try {
		const r = await frappe.db.get_value("User", v.ask_user, "full_name");
		name = (r && r.message && r.message.full_name) || name;
	} catch (e) {
		// keep the user id if the name cannot be read
	}
	const who = anant.esc(name);
	const have = mine === null || mine === undefined ? null : Number(mine) || 0;
	if (have === null) {
		return __("On acceptance, {1}% of the work share will be transferred to {0} from your share, or from the Task Owner's share if you are not assigned to the task. Submit the request?", [who, offered]);
	}
	const left = Math.round((have - offered) * 100) / 100;
	if (left <= 0) {
		return `<p><strong>${__("This transfers your entire work share.")}</strong></p>`
			+ `<p>${__("On acceptance, your {1}% share will be transferred to {0} and you will remain assigned with 0%. Submit the request?", [who, offered])}</p>`;
	}
	return __("On acceptance, {1}% of your work share will be transferred to {0} and you will retain {2}%. Submit the request?", [who, offered, left]);
};

anant.dialogs.submit_for_review = (task, action) =>
	anant.dialogs._run(
		__("Submit for Review"),
		[{ fieldtype: "Small Text", fieldname: "notes", label: __("Summary of Work Completed"),
			description: __("Shared with the reviewer together with the task attachments.") }],
		__(action),
		"task.move",
		(v) => ({ task, action, notes: v.notes }),
		{ done: __("Submitted for review") }
	);

anant.dialogs.recommend = (round_name) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title: __("Your Recommendation"),
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Remarks for Approver") }],
		});
		const send = (recommendation, $b) => {
			const notes = d.get_value("notes");
			if (recommendation === "Changes needed" && !notes) {
				frappe.msgprint(__("Specify the amendments required."));
				return;
			}
			anant.call("task.recommend", { round_name, recommendation, notes }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: __("Recommendation submitted"), indicator: "green" });
				resolve(r);
			});
		};
		d.set_primary_action(__("Recommend Approval"), () => send("Approve", d.get_primary_btn()));
		d.set_secondary_action_label(__("Recommend Amendment"));
		d.set_secondary_action(() => send("Changes needed", d.get_secondary_btn()));
		d.show();
	});

anant.dialogs.decide = (round_name) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title: __("Review Decision"),
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Remarks for Assigned Users") }],
		});
		const send = (decision, $b) => {
			const notes = d.get_value("notes");
			if (decision === "Sent back" && !notes) {
				frappe.msgprint(__("Enter remarks describing the amendments required."));
				return;
			}
			anant.call("task.decide", { round_name, decision, notes }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: decision === "Approved" ? __("Approved") : __("Returned for Amendment"), indicator: "green" });
				resolve(r);
			});
		};
		d.set_primary_action(__("Approve"), () => send("Approved", d.get_primary_btn()));
		d.set_secondary_action_label(__("Return for Amendment"));
		d.set_secondary_action(() => send("Sent back", d.get_secondary_btn()));
		d.show();
	});

anant.dialogs.answer = (method, name, title, yes = __("Accept"), no = __("Decline"), intro = "") =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title,
			size: intro ? "large" : "small",
			fields: [
				...(intro ? [{ fieldtype: "HTML", fieldname: "intro", options: intro }] : []),
				{ fieldtype: "Small Text", fieldname: "notes", label: __("Remarks") },
			],
		});
		const key = method.includes("decide") ? "approve" : "accept";
		const send = (val, $b) =>
			anant.call(method, { name, [key]: val, notes: d.get_value("notes") }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: __("Response submitted"), indicator: "green" });
				resolve(r);
			});
		d.set_primary_action(yes, () => send(1, d.get_primary_btn()));
		d.set_secondary_action_label(no);
		d.set_secondary_action(() => send(0, d.get_secondary_btn()));
		d.show();
	});

// One approval with everything needed to decide it, then Approve or Reject (notes needed to reject).
const KIND = {
	extension: { label: __("Deadline Extension"), color: "blue", method: "task.decide_time" },
	handover: { label: __("Task Handover"), color: "purple", method: "task.decide_handover" },
	leave: { label: __("Task Exit"), color: "orange", method: "task.decide_handover" },
	help: { label: __("Collaboration Request"), color: "green", method: "task.decide_help" },
	help_info: { label: __("Collaboration Request"), color: "green", method: null },
};
// What the new owner sees before accepting a hand over: why, the instructions and the files.
anant.dialogs.handover_brief = (r) => {
	const rows = [];
	if (r.nominated_by) rows.push([__("Nominated By"), anant.esc(r.nominated_by)]);
	rows.push([__("From"), anant.esc(r.from_name || "")]);
	if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
	rows.push([__("Instructions"), r.instructions ? `<div class="anant-summary-reason">${anant.esc(r.instructions)}</div>` : `<span class="text-muted">${__("Not provided")}</span>`]);
	if ((r.files || []).length) {
		rows.push([__("Supporting Documents"), `<ul class="list-unstyled">${r.files.map((f) => {
			const url = anant.ui.safe_url(f.file);
			return url ? `<li><a href="${anant.esc(url)}" target="_blank" rel="noopener noreferrer">${anant.esc(f.file_name || f.file)}</a></li>` : "";
		}).join("")}</ul>`]);
	}
	return `<dl class="anant-summary">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
};

// What someone asked to collaborate sees before answering: the task, who asks, the share and why.
anant.dialogs.help_brief = (r) => {
	const rows = [
		[__("Task"), anant.ui.task_link(r.task, r.task_subject)],
		[__("Requested By"), anant.esc(r.from_name || "")],
		[__("Work Share"), Number(r.share_offered) > 0
			? __("{0}% of the work share is transferred to you on acceptance", [anant.esc(r.share_offered)])
			: `<span class="text-muted">${__("No work share offered")}</span>`],
	];
	if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
	return `<dl class="anant-summary">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
};

anant.approval_kind = (r) => KIND[r.kind] || { label: r.kind, color: "gray", method: null };

// What a later due date does to the tasks that depend on this one ("" when nothing slips).
anant.cascade_text = (c) => {
	if (!c || !c.affected_count) return "";
	const ms = (c.milestones_affected || []).length;
	return ms
		? __("Schedule impact: {0} downstream task(s) delayed by up to {1} day(s), including {2} milestone(s).", [c.affected_count, c.max_slip_days, ms])
		: __("Schedule impact: {0} downstream task(s) delayed by up to {1} day(s).", [c.affected_count, c.max_slip_days]);
};

anant.approval_detail = (r) => {
	if (r.kind === "extension") {
		const step = r.step_label || __("Pending Approval");
		return r.extra_days > 0
			? __("+{0} days, to {1} ({2})", [r.extra_days, anant.ui.date(r.new_end_date), step])
			: __("Due {0} ({1})", [anant.ui.date(r.new_end_date), step]);
	}
	if (r.kind === "leave") {
		const items = r.checklist || [];
		if (!items.length) return __("No exit checklist");
		const done = items.filter((i) => i.done).length;
		return done === items.length ? __("Exit checklist complete") : __("{0} of {1} checklist items completed", [done, items.length]);
	}
	if (r.kind === "handover") return r.to_name ? __("New Task Owner: {0}", [r.to_name]) : __("Task Handover");
	if (r.kind === "help" || r.kind === "help_info") {
		const share = r.share_offered ? __("{0}% share offered", [r.share_offered]) : __("No work share offered");
		return r.to_name ? `${__("Collaborator: {0}", [r.to_name])} · ${share}` : share;
	}
	return "";
};

anant.dialogs.decide_request = (r) =>
	new Promise((resolve) => {
		const kind = anant.approval_kind(r);
		const rows = [
			[__("Task"), `${anant.ui.task_link(r.task, r.task_subject)}<div class="text-muted small">${anant.esc(r.task)}${r.project ? " · " + anant.esc(r.project) : ""}</div>`],
			[__("Requested By"), anant.ui.person(r.from_user, r.from_name)],
		];
		if (r.kind === "extension") {
			rows.push([__("Current Due Date"), anant.esc(anant.ui.date(r.current_end_date) || __("No due date"))]);
			rows.push([__("Proposed Due Date"), `${anant.esc(anant.ui.date(r.new_end_date))} ${r.extra_days > 0 ? `<span class="anant-detail-badge">+${cint(r.extra_days)} ${__("days")}</span>` : ""}`]);
			rows.push([__("Approval Level"), anant.esc(r.step_label || "")]);
			const effect = anant.cascade_text(r.cascade);
			if (effect) rows.push([__("Schedule Impact"), anant.esc(__("If {0} days are granted: {1}", [r.extra_days, effect]))]);
		}
		if (r.applied_rule && r.rule_breaches) {
			rows.push([__("Rule"), anant.esc(r.applied_rule)]);
			rows.push([__("Limits Exceeded"), `<div class="anant-summary-reason">${anant.esc(r.rule_breaches)}</div>`]);
		}
		if (r.kind === "handover" || r.kind === "leave") {
			if (!r.needs_new_owner) {
				rows.push([r.kind === "leave" ? __("Successor") : __("New Task Owner"),
					r.to_user ? anant.ui.person(r.to_user, r.to_name) : __("None. The work share reverts to the Task Owner.")]);
			}
			if ((r.checklist || []).length) {
				rows.push([__("Exit Checklist"), `<ul class="anant-checklist">${r.checklist
					.map((i) => `<li>${i.done ? "✓" : "✗"} ${anant.esc(i.item)}</li>`).join("")}</ul>`]);
			}
		}
		if (r.kind === "help") {
			rows.push([__("Collaborator"), anant.ui.person(r.to_user, r.to_name)]);
			rows.push([__("Work Share Offered"), `${r.share_offered || 0}%`]);
			rows.push(["", `<span class="text-muted small">${__("{0} does not have access to this project. Approval grants access to this task and its project.", [anant.esc(r.to_name || "")])}</span>`]);
		}
		if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
		if (r.age_hours != null) rows.push([__("Pending"), anant.ui.age_pill(r)]);
		if (r.acting_for) rows.push(["", anant.ui.acting(r)]);
		const url = anant.ui.safe_url(r.evidence);
		if (url) rows.push([__("Supporting Evidence"), `<a href="${anant.esc(url)}" target="_blank" rel="noopener noreferrer">${__("View Evidence")}</a>`]);
		const d = new frappe.ui.Dialog({
			title: __("{0}: Review and Decision", [anant.esc(kind.label)]),
			size: "large",
			fields: [
				{ fieldtype: "HTML", fieldname: "summary" },
				...(r.kind === "extension" ? [{ fieldtype: "Int", fieldname: "days", label: __("Days Granted"), default: r.extra_days || r.asked_days || 1,
					description: [__("Requested: {0} days.", [r.asked_days || r.extra_days || 0]),
						r.max_days && !r.needs_higher_approval ? __("Maximum permitted by rule: {0}.", [r.max_days]) : ""].filter(Boolean).join(" ") }] : []),
				...(r.needs_new_owner ? [{ fieldtype: "Link", fieldname: "to_user", label: __("New Task Owner"), options: "User",
					description: __("{0} is the current Task Owner. Select a new Task Owner before approving.", [anant.esc(r.from_name || "")]),
					get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) }] : []),
				{ fieldtype: "Small Text", fieldname: "notes", label: __("Remarks"), description: __("Mandatory when rejecting.") },
			],
		});
		d.fields_dict.summary.$wrapper.html(`<dl class="anant-summary">${rows
			.map(([k, v]) => `<dt>${anant.esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>`);
		const send = (approve, $b) => {
			const notes = d.get_value("notes");
			if (!approve && !(notes || "").trim()) {
				frappe.msgprint(__("Enter remarks stating the reason for rejection."));
				return;
			}
			const args = { name: r.name, approve: approve ? 1 : 0, notes };
			if (r.kind === "extension" && approve) {
				args.days = cint(d.get_value("days"));
				if (args.days < 1) return frappe.msgprint(__("Grant at least 1 day."));
				if (r.max_days && !r.needs_higher_approval && frappe.session.user !== "Administrator" && args.days > r.max_days)
					return frappe.msgprint(__("A maximum of {0} days can be granted.", [r.max_days]));
			}
			if (r.needs_new_owner) {
				args.to_user = d.get_value("to_user");
				if (approve && !args.to_user) return frappe.msgprint(__("Select the new Task Owner before approving."));
			}
			anant.call(kind.method, args, $b).then((res) => {
				d.hide();
				frappe.show_alert({ message: approve ? __("Approved") : __("Rejected"), indicator: approve ? "green" : "orange" });
				resolve(res);
			});
		};
		d.set_primary_action(__("Approve"), () => send(true, d.get_primary_btn()));
		d.set_secondary_action_label(__("Reject"));
		d.set_secondary_action(() => send(false, d.get_secondary_btn()));
		d.show();
		d.get_secondary_btn().removeClass("btn-default btn-secondary").addClass("btn-danger");
	});

// Mark the fixes on a corrective action done.
anant.dialogs.fixes = (quality_action) =>
	anant.get("task.fix_list", { quality_action }).then(
		(qa) =>
			new Promise((resolve) => {
				const open = qa.rows.filter((r) => r.status !== "Completed");
				const d = new frappe.ui.Dialog({
					title: __("Corrective Measures: {0}", [anant.esc(qa.name)]),
					size: "large",
					fields: [{ fieldtype: "HTML", fieldname: "rows" }],
				});
				const draw = () =>
					d.fields_dict.rows.$wrapper.html(
						qa.rows.length
							? `<div class="anant-table-wrap"><table class="table table-sm"><thead><tr><th>${__("Finding")}</th><th>${__("Responsible Person")}</th>
							<th>${__("Action Taken")}</th><th></th></tr></thead><tbody>${qa.rows
								.map((r) => `<tr data-row="${anant.esc(r.name)}"><td>${anant.esc(r.problem || "")}</td><td>${anant.esc(r.responsible_name || "")}</td>
								<td>${r.status === "Completed" ? anant.esc(r.resolution || "") : `<input type="text" class="form-control input-sm" data-resolution aria-label="${__("Action Taken")}">`}</td>
								<td>${r.status === "Completed" ? `<span class="indicator-pill green">${__("Closed")}</span>`
									: `<button class="btn btn-xs btn-primary" data-fix>${__("Close")}</button>`}</td></tr>`)
								.join("")}</tbody></table></div>`
							: anant.ui.empty(__("No corrective measures are listed on this corrective action."))
					);
				draw();
				d.fields_dict.rows.$wrapper.on("click", "[data-fix]", function () {
					const $tr = $(this).closest("tr");
					const resolution = $tr.find("[data-resolution]").val();
					if (!(resolution || "").trim()) return frappe.msgprint(__("Enter the action taken to resolve the finding."));
					anant.call("task.complete_fix", { quality_action, row_name: $tr.data("row"), resolution }, $(this)).then((res) => {
						const row = qa.rows.find((x) => x.name === $tr.data("row"));
						row.status = "Completed";
						row.resolution = resolution;
						draw();
						frappe.show_alert({ message: res.status === "Completed" ? __("All corrective measures closed") : __("Corrective measure closed"), indicator: "green" });
						if (res.status === "Completed") { d.hide(); resolve(res); }
					});
				});
				d.onhide = () => resolve();
				d.show();
				if (!open.length) frappe.show_alert({ message: __("All corrective measures are already closed."), indicator: "green" });
			})
	);

anant.dialogs.stop_work = (name) =>
	anant.dialogs._run(
		__("Stop Work"),
		[{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason for Stop Work"), reqd: 1 }],
		__("Stop Work"),
		"task.stop_work",
		(v) => ({ name, reason: v.reason }),
		{ done: __("Work Stopped"),
			intro: __("The task cannot progress until a safety re-inspection is passed. Assigned users and the project manager are notified.") }
	);

// Record a quality or safety check: one row per check point.
anant.dialogs.record_check = (doctype, name) =>
	anant.get("task.check_detail", { doctype, name }).then(
		(check) =>
			new Promise((resolve) => {
				const safety = doctype === "Anant Safety Inspection";
				const d = new frappe.ui.Dialog({
					title: anant.esc(`${check.template} · ${check.task_subject || check.task}`),
					size: "large",
					fields: [{ fieldtype: "HTML", fieldname: "rows" }, { fieldtype: "Small Text", fieldname: "notes",
						label: __("Remarks"), default: check.notes }],
				});
				const answer_input = (r) => {
					if (r.answer_type === "Reading") {
						return `<input type="text" inputmode="decimal" class="form-control anant-reading" data-f="reading" value="${anant.esc(r.reading || "")}"
							placeholder="${r.min_value || r.max_value ? `${r.min_value ?? ""} – ${r.max_value || ""} ${anant.esc(r.unit || "")}` : anant.esc(r.expected_value || "")}"
							aria-label="${anant.esc(r.check_point)}">`;
					}
					// large toggle pills instead of a drop-down, easy to hit with a thumb on site
					const opts = r.answer_type === "Safe or not safe"
						? [["Safe", "is-pass"], ["Not safe", "is-fail"], ["N/A", "is-na"]]
						: [["Yes", r.expected_value === "No" ? "is-fail" : "is-pass"], ["No", r.expected_value === "No" ? "is-pass" : "is-fail"], ["N/A", "is-na"]];
					return `<div class="anant-seg" role="radiogroup" aria-label="${anant.esc(r.check_point)}">
						<input type="hidden" data-f="reading" value="${anant.esc(r.reading || "")}">${opts
							.map(([o, tone]) => `<button type="button" role="radio" class="anant-seg-btn ${tone} ${r.reading === o ? "is-on" : ""}"
								aria-checked="${r.reading === o}" data-value="${o}">${__(o)}</button>`)
							.join("")}</div>`;
				};
				const rows = check.readings
					.map(
						(r) => `<tr data-idx="${r.idx}">
						<td>${anant.esc(r.check_point)}${r.required ? "" : ` <span class="text-muted">(${__("optional")})</span>`}
							<div class="text-muted small">${r.expected_value ? __("Expected") + ": " + anant.esc(r.expected_value) : ""}</div></td>
						<td class="anant-answer-cell">${answer_input(r)}</td>
						${safety ? `<td style="width: 16%"><select class="form-control input-sm" data-f="severity" aria-label="${__("Severity")}">
							${["", "Low", "Medium", "High", "Critical"].map((o) => `<option ${r.severity === o ? "selected" : ""} value="${o}">${__(o)}</option>`).join("")}
							</select></td>` : ""}
						<td><input type="text" class="form-control input-sm" data-f="remarks" value="${anant.esc(r.remarks || "")}"
							placeholder="${__("Remarks")}" aria-label="${__("Remarks")}"></td>
						<td><div class="anant-photo"><input type="hidden" data-f="photo" value="${anant.esc(r.photo || "")}">
							<span class="anant-photo-thumb">${anant.ui.safe_url(r.photo) ? `<a href="${anant.esc(r.photo)}" target="_blank" rel="noopener"><img src="${anant.esc(r.photo)}" alt="${__("Photo")}"></a>` : ""}</span>
							<label class="btn btn-xs btn-default anant-photo-btn">${r.photo ? __("Change") : __("Add Photo")}
								<input type="file" accept="image/*" capture="environment" class="anant-visually-hidden" data-photo-input></label></div></td>
						<td class="anant-result">${r.result ? `<span class="indicator-pill ${r.result === "Pass" ? "green" : r.result === "Fail" ? "red" : "gray"}">${__(r.result)}</span>` : ""}</td>
					</tr>`
					)
					.join("");
				d.fields_dict.rows.$wrapper.html(`<div class="anant-table-wrap"><table class="table table-sm anant-check-table">
					<thead><tr><th>${__("Inspection Point")}</th><th>${safety ? __("Response") : __("Reading")}</th>
					${safety ? `<th>${__("Severity")}</th>` : ""}<th>${__("Remarks")}</th><th>${__("Photo")}</th><th>${__("Result")}</th></tr></thead>
					<tbody>${rows}</tbody></table></div>`);
				const $rows = d.fields_dict.rows.$wrapper;
				$rows.on("click", ".anant-seg-btn", function () {
					const $seg = $(this).closest(".anant-seg");
					const on = !$(this).hasClass("is-on");
					$seg.find(".anant-seg-btn").removeClass("is-on").attr("aria-checked", "false");
					if (on) $(this).addClass("is-on").attr("aria-checked", "true");
					$seg.find("[data-f=reading]").val(on ? $(this).data("value") : "");
				});
				// photos straight from the phone camera (or a file on a computer), uploaded with
				// Frappe's own upload API as private files; saving the readings attaches them to this check
				$rows.on("change", "[data-photo-input]", function () {
					const file = this.files && this.files[0];
					if (!file) return;
					const $cell = $(this).closest(".anant-photo");
					const $label = $cell.find(".anant-photo-btn");
					const form = new FormData();
					form.append("file", file, file.name);
					form.append("is_private", 1);
					$label.addClass("anant-busy");
					fetch("/api/method/upload_file", {
						method: "POST",
						body: form,
						headers: { "X-Frappe-CSRF-Token": frappe.csrf_token, Accept: "application/json" },
					})
						.then((res) => res.json().then((body) => ({ ok: res.ok, body })))
						.then(({ ok, body }) => {
							const url = ok && body.message && body.message.file_url;
							if (!url) throw new Error("upload failed");
							$cell.find("[data-f=photo]").val(url);
							if (anant.ui.safe_url(url)) {
								$cell.find(".anant-photo-thumb").html(`<a href="${anant.esc(url)}" target="_blank" rel="noopener"><img src="${anant.esc(url)}" alt="${__("Photo")}"></a>`);
							}
						})
						.catch(() => frappe.msgprint(__("The photo could not be uploaded. Please try again.")))
						.finally(() => $label.removeClass("anant-busy"));
				});
				const collect = () =>
					d.fields_dict.rows.$wrapper
						.find("tr[data-idx]")
						.map(function () {
							const out = { idx: $(this).data("idx") };
							$(this).find("[data-f]").each(function () {
								out[$(this).data("f")] = $(this).val();
							});
							return out;
						})
						.get();
				const send = (finish, $b) =>
					anant
						.call("task.save_check", { doctype, name, readings: collect(), notes: d.get_value("notes"), finish }, $b)
						.then((r) => {
							d.hide();
							frappe.show_alert({ message: finish ? __("Inspection {0}", [__(r.status)]) : __("Saved"),
								indicator: r.status === "Failed" ? "red" : "green" });
							resolve(r);
						});
				d.set_primary_action(__("Complete Inspection"), () => send(1, d.get_primary_btn()));
				d.set_secondary_action_label(__("Save Draft"));
				d.set_secondary_action(() => send(0, d.get_secondary_btn()));
				d.show();
			})
	);
