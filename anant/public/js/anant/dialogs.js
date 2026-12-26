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
			if (rule.min_days_before_due) limits.push(__("at least {0} days before the due date", [rule.min_days_before_due]));
			if (rule.owner_only) limits.push(__("Task Owner only"));
		}
		const after = rule && rule.refers ? __("Requests beyond a limit go to a higher approver.") : "";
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
				{ fieldtype: "Date", fieldname: "new_end_date", label: __("New due date"), reqd: 1,
					description: current_end ? __("Now due {0}", [anant.ui.date(current_end)]) : "" },
				{ fieldtype: "HTML", fieldname: "impact_note", options: "" },
				{ fieldtype: "Small Text", fieldname: "reason", label: __("Why do you need more time?"), reqd: 1 },
				{ fieldtype: "Attach", fieldname: "evidence", label: __("Evidence"), reqd: rule && rule.evidence_required ? 1 : 0,
					description: __("Add evidence such as delivery notes or photos") },
			],
			__("Send request"),
			"task.ask_for_time",
			(v) => ({ task, new_end_date: v.new_end_date, reason: v.reason, evidence: v.evidence }),
			{ done: __("Request sent"),
				intro: __("Your project manager decides, and says how many days you get. Some companies add a second step."),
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
			: `<p class="text-muted small">${__("No documents or images added.")}</p>`}
			<button class="btn btn-xs btn-default" data-add-files>${__("Add documents or images")}</button></div>`);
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
		__("Hand over task"),
		[
			{ fieldtype: "Select", fieldname: "from_user", label: __("Hand over from"), reqd: 1,
				options: team.map((m) => ({ value: m.user, label: `${m.name || m.user} (${__(m.member_role)})` })),
				default: owner },
			{ fieldtype: "Link", fieldname: "to_user", label: __("New owner"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Why is it handed over?"), reqd: 1 },
			{ fieldtype: "Text", fieldname: "instructions", label: __("Hand over instructions"),
				description: __("Where things stand, what is left to do, who to talk to.") },
			{ fieldtype: "HTML", fieldname: "files_html", label: __("Documents and images") },
		],
		__("Send to new owner"),
		"task.hand_over",
		(v) => ({ task, handover_type: "Hand over", from_user: v.from_user, to_user: v.to_user, reason: v.reason,
			instructions: v.instructions, files: files.map((f) => f.file_url) }),
		{ done: __("Hand over sent"), size: "large",
			intro: __("The new owner sees your instructions and files and accepts. When they do, the hand over is done; it needs no other approval."),
			on_show: (dlg) => { d = dlg; draw_files(); } }
	);
	return p;
};

// Leave this task: the person leaving gives a reason and ticks the exit checklist. A project
// manager approves, and picks the new owner when the person leaving owns the task.
anant.dialogs.leave = (task, checklist) => {
	const fields = [{ fieldtype: "Small Text", fieldname: "reason", label: __("Why are you leaving this task?"), reqd: 1 }];
	if ((checklist || []).length) fields.push({ fieldtype: "Section Break", label: __("Before you leave") });
	(checklist || []).forEach((item, i) => fields.push({ fieldtype: "Check", fieldname: "c" + i, label: item }));
	return anant.dialogs._run(
		__("Leave this task"),
		fields,
		__("Send request"),
		"task.hand_over",
		(v) => ({
			task,
			handover_type: "Leave this task",
			reason: v.reason,
			checklist: (checklist || []).map((item, i) => ({ item, done: v["c" + i] ? 1 : 0 })),
		}),
		{ done: __("Request sent"),
			intro: __("A project manager approves your request. If you own the task, they also pick who owns it next.") }
	);
};

// What the reason box is called for a step that sends work back: a rejection is not an amendment.
anant.dialogs.reason_label = (action) => {
	const a = String(action || "").toLowerCase();
	if (/reject|declin|disapprov|not approv/.test(a)) return __("Reason for rejection");
	if (!a || /amend|change|rework|revis|send back|sent back|return|redo|fix/.test(a)) return __("Reason for amendment");
	return __("Reason for '{0}'", [__(action)]);
};

// Sending work back always needs a reason. It is saved as the task's Amendment Remarks.
anant.dialogs.request_amendment = (task, action) =>
	anant.dialogs._run(
		__(action || "Send back"),
		[{ fieldtype: "Small Text", fieldname: "notes", label: anant.dialogs.reason_label(action), reqd: 1,
			description: __("Saved on the task as Amendment Remarks, so the people doing the work see what to change.") }],
		__(action || "Send back"),
		"task.move",
		(v) => ({ task, action, notes: v.notes }),
		{ done: action ? __("{0}: done", [__(action)]) : __("Sent back") }
	);

// Run one workflow step from any screen: the right dialog for steps that need words.
// A workflow step at a review level (for example Recommend Approval, or Request Amendment).
// Steps that send work back need the reason; the others take optional notes.
anant.dialogs.level_action = (round_name, step, roles = []) =>
	anant.dialogs._run(
		__(step.action),
		[{ fieldtype: "Small Text", fieldname: "notes", reqd: step.needs_reason ? 1 : 0,
			label: step.needs_reason ? anant.dialogs.reason_label(step.action) : step.next_state ? __("Notes for {0}", [step.next_state]) : __("Notes") }],
		__(step.action),
		"task.review_action",
		(v) => ({ round_name, action: step.action, notes: v.notes }),
		{ done: __("{0}: done", [__(step.action)]),
			intro: [
				(roles || []).length ? __("You take this step as {0}.", [anant.esc(roles.join(", "))]) : "",
				step.next_state ? __("The task moves to {0}.", [anant.esc(step.next_state)]) : "",
			].filter(Boolean).join(" ") }
	);

anant.dialogs.run_step = (task, step) => {
	if (step.needs_reason) return anant.dialogs.request_amendment(task, step.action);
	if (step.open_review) return anant.dialogs.submit_for_review(task, step.action);
	return anant.call("task.move", { task, action: step.action }).then((r) => {
		frappe.show_alert({ message: __("{0}: done", [__(step.action)]), indicator: "green" });
		return r;
	});
};

anant.dialogs.postpone_check = (doctype, name) =>
	anant.dialogs._run(
		__("Postpone inspection"),
		[
			{ fieldtype: "Date", fieldname: "until", label: __("New date"), reqd: 1 },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Why is it postponed?"), reqd: 1 },
		],
		__("Postpone"),
		"task.postpone_check",
		(v) => ({ doctype, name, ...v }),
		{ done: __("Inspection postponed"), intro: __("The inspection still has to be done before the task is done.") }
	);

anant.dialogs.waive_check = (doctype, name) =>
	anant.dialogs._run(
		__("Waive inspection"),
		[{ fieldtype: "Small Text", fieldname: "reason", label: __("Why is this inspection not needed?"), reqd: 1 }],
		__("Waive"),
		"task.waive_check",
		(v) => ({ doctype, name, ...v }),
		{ done: __("Inspection waived"), intro: __("A waived inspection no longer stops the task from being done. The reason is kept in the task's activity.") }
	);

// Out of office: name someone to review, approve and decide in your place.
anant.dialogs.out_of_office = () =>
	anant.dialogs._run(
		__("Out of office"),
		[
			{ fieldtype: "Link", fieldname: "to_user", label: __("Who acts in your place?"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Date", fieldname: "from_date", label: __("From"), reqd: 1, default: frappe.datetime.get_today() },
			{ fieldtype: "Date", fieldname: "to_date", label: __("To"), reqd: 1 },
			{ fieldtype: "Link", fieldname: "company", label: __("Only for company"), options: "Company",
				description: __("Leave empty for every company.") },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason") },
		],
		__("Save"),
		"task.set_delegation",
		(v) => v,
		{ done: __("Saved"), intro: __("They see your reviews and approvals and can act on them. Each action is logged under their name, acting for you. They still cannot act on tasks they or you are on.") }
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
		{ fieldtype: "Link", fieldname: "department", label: __("Team"), options: "Department" },
		{ fieldtype: "Small Text", fieldname: "reason", label: __("What collaboration is needed?"), reqd: 1 },
		{ fieldtype: "Percent", fieldname: "share_offered", label: __("Share of work to offer"), default: 0,
			description: task
				? __("Taken from your share ({0}%) if they accept.", [my_share || 0])
				: __("Taken from your share on the task (or the owner's, if you are a manager who is not one of its users).") }
	);
	return anant.dialogs._run(
		__("Request collaboration"),
		fields,
		__("Send request"),
		"task.ask_for_help",
		(v) => ({ ...v, task: task || v.task }),
		{ done: __("Collaboration request sent"),
			intro: __("If they accept, they join the task users and the shares are adjusted. Someone who cannot see the project yet needs a manager's approval first."),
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
		return __("If {0} accepts, {1}% of the work on this task moves to them from your share (or the Task Owner's, if you are not one of the task users). Send the request?", [who, offered]);
	}
	const left = Math.round((have - offered) * 100) / 100;
	if (left <= 0) {
		return `<p><strong>${__("This gives away all of your share.")}</strong></p>`
			+ `<p>${__("If {0} accepts, your {1}% moves to them and you stay on the task with 0%. Send the request?", [who, offered])}</p>`;
	}
	return __("If {0} accepts, {1}% of your share moves to them and you keep {2}%. Send the request?", [who, offered, left]);
};

anant.dialogs.submit_for_review = (task, action) =>
	anant.dialogs._run(
		__("Submit for review"),
		[{ fieldtype: "Small Text", fieldname: "notes", label: __("What did you change?"),
			description: __("The reviewer sees this with your attachments.") }],
		__(action),
		"task.move",
		(v) => ({ task, action, notes: v.notes }),
		{ done: __("Submitted") }
	);

anant.dialogs.recommend = (round_name) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title: __("Your recommendation"),
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes for the approver") }],
		});
		const send = (recommendation, $b) => {
			const notes = d.get_value("notes");
			if (recommendation === "Changes needed" && !notes) {
				frappe.msgprint(__("Say what needs to change."));
				return;
			}
			anant.call("task.recommend", { round_name, recommendation, notes }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: __("Recommendation sent"), indicator: "green" });
				resolve(r);
			});
		};
		d.set_primary_action(__("Recommend approve"), () => send("Approve", d.get_primary_btn()));
		d.set_secondary_action_label(__("Recommend changes"));
		d.set_secondary_action(() => send("Changes needed", d.get_secondary_btn()));
		d.show();
	});

anant.dialogs.decide = (round_name) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title: __("Decision"),
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes for the task users") }],
		});
		const send = (decision, $b) => {
			const notes = d.get_value("notes");
			if (decision === "Sent back" && !notes) {
				frappe.msgprint(__("Add notes so the team knows what to change."));
				return;
			}
			anant.call("task.decide", { round_name, decision, notes }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: decision === "Approved" ? __("Approved") : __("Sent back"), indicator: "green" });
				resolve(r);
			});
		};
		d.set_primary_action(__("Approve"), () => send("Approved", d.get_primary_btn()));
		d.set_secondary_action_label(__("Send back with notes"));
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
				{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes") },
			],
		});
		const key = method.includes("decide") ? "approve" : "accept";
		const send = (val, $b) =>
			anant.call(method, { name, [key]: val, notes: d.get_value("notes") }, $b).then((r) => {
				d.hide();
				frappe.show_alert({ message: __("Answer sent"), indicator: "green" });
				resolve(r);
			});
		d.set_primary_action(yes, () => send(1, d.get_primary_btn()));
		d.set_secondary_action_label(no);
		d.set_secondary_action(() => send(0, d.get_secondary_btn()));
		d.show();
	});

// One approval with everything needed to decide it, then Approve or Reject (notes needed to reject).
const KIND = {
	extension: { label: __("Deadline extension"), color: "blue", method: "task.decide_time" },
	handover: { label: __("Hand over"), color: "purple", method: "task.decide_handover" },
	leave: { label: __("Leave task"), color: "orange", method: "task.decide_handover" },
	help: { label: __("Collaboration request"), color: "green", method: "task.decide_help" },
	help_info: { label: __("Collaboration request"), color: "green", method: null },
};
// What the new owner sees before accepting a hand over: why, the instructions and the files.
anant.dialogs.handover_brief = (r) => {
	const rows = [];
	if (r.nominated_by) rows.push([__("Nominated by"), anant.esc(r.nominated_by)]);
	rows.push([__("From"), anant.esc(r.from_name || "")]);
	if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
	rows.push([__("Instructions"), r.instructions ? `<div class="anant-summary-reason">${anant.esc(r.instructions)}</div>` : `<span class="text-muted">${__("None given")}</span>`]);
	if ((r.files || []).length) {
		rows.push([__("Documents and images"), `<ul class="list-unstyled">${r.files.map((f) => {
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
		[__("Asked by"), anant.esc(r.from_name || "")],
		[__("Share of work"), Number(r.share_offered) > 0
			? __("{0}% of the work moves to you if you accept", [anant.esc(r.share_offered)])
			: `<span class="text-muted">${__("No share offered")}</span>`],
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
		? __("Cascade impact: delays {0} downstream task(s) by up to {1} day(s), including {2} milestone(s).", [c.affected_count, c.max_slip_days, ms])
		: __("Cascade impact: delays {0} downstream task(s) by up to {1} day(s).", [c.affected_count, c.max_slip_days]);
};

anant.approval_detail = (r) => {
	if (r.kind === "extension") {
		const step = r.step_label || __("Waiting for approval");
		return r.extra_days > 0
			? __("+{0} days → {1} ({2})", [r.extra_days, anant.ui.date(r.new_end_date), step])
			: __("Due {0} ({1})", [anant.ui.date(r.new_end_date), step]);
	}
	if (r.kind === "leave") {
		const items = r.checklist || [];
		if (!items.length) return __("No exit checklist");
		const done = items.filter((i) => i.done).length;
		return done === items.length ? __("Exit checklist complete") : __("{0} of {1} checklist items done", [done, items.length]);
	}
	if (r.kind === "handover") return r.to_name ? __("New owner: {0}", [r.to_name]) : __("Hand over");
	if (r.kind === "help" || r.kind === "help_info") {
		return r.share_offered ? __("{0}% share offered", [r.share_offered]) : __("No share offered");
	}
	return "";
};

anant.dialogs.decide_request = (r) =>
	new Promise((resolve) => {
		const kind = anant.approval_kind(r);
		const rows = [
			[__("Task"), `${anant.ui.task_link(r.task, r.task_subject)}<div class="text-muted small">${anant.esc(r.task)}${r.project ? " · " + anant.esc(r.project) : ""}</div>`],
			[__("Asked by"), `${anant.ui.avatar(r.from_user)} ${anant.esc(r.from_name || "")}`],
		];
		if (r.kind === "extension") {
			rows.push([__("Now due"), anant.esc(anant.ui.date(r.current_end_date) || __("No due date"))]);
			rows.push([__("New due date"), `${anant.esc(anant.ui.date(r.new_end_date))} ${r.extra_days > 0 ? `<span class="anant-detail-badge">+${cint(r.extra_days)} ${__("days")}</span>` : ""}`]);
			rows.push([__("Step"), anant.esc(r.step_label || "")]);
			const effect = anant.cascade_text(r.cascade);
			if (effect) rows.push([__("Effect on other tasks"), anant.esc(__("If {0} days are given: {1}", [r.extra_days, effect]))]);
		}
		if (r.applied_rule && r.rule_breaches) {
			rows.push([__("Rule"), anant.esc(r.applied_rule)]);
			rows.push([__("Limits exceeded"), `<div class="anant-summary-reason">${anant.esc(r.rule_breaches)}</div>`]);
		}
		if (r.kind === "handover" || r.kind === "leave") {
			if (!r.needs_new_owner) {
				rows.push([r.kind === "leave" ? __("Who takes over") : __("New owner"),
					r.to_user ? `${anant.ui.avatar(r.to_user)} ${anant.esc(r.to_name || "")}` : __("No one: their share goes back to the owner")]);
			}
			if ((r.checklist || []).length) {
				rows.push([__("Exit checklist"), `<ul class="anant-checklist">${r.checklist
					.map((i) => `<li>${i.done ? "✓" : "✗"} ${anant.esc(i.item)}</li>`).join("")}</ul>`]);
			}
		}
		if (r.kind === "help") {
			rows.push([__("Collaborator"), `${anant.ui.avatar(r.to_user)} ${anant.esc(r.to_name || "")}`]);
			rows.push([__("Share offered"), `${r.share_offered || 0}%`]);
			rows.push(["", `<span class="text-muted small">${__("{0} cannot see this project yet. Approving lets them see this task and its project.", [anant.esc(r.to_name || "")])}</span>`]);
		}
		if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
		if (r.age_hours != null) rows.push([__("Waiting"), anant.ui.age_pill(r)]);
		if (r.acting_for) rows.push(["", anant.ui.acting(r)]);
		const url = anant.ui.safe_url(r.evidence);
		if (url) rows.push([__("Evidence"), `<a href="${anant.esc(url)}" target="_blank" rel="noopener noreferrer">${__("Open evidence")}</a>`]);
		const d = new frappe.ui.Dialog({
			title: __("{0}: your decision", [anant.esc(kind.label)]),
			size: "large",
			fields: [
				{ fieldtype: "HTML", fieldname: "summary" },
				...(r.kind === "extension" ? [{ fieldtype: "Int", fieldname: "days", label: __("Days to give"), default: r.extra_days || r.asked_days || 1,
					description: [__("Asked for {0} days.", [r.asked_days || r.extra_days || 0]),
						r.max_days && !r.needs_higher_approval ? __("The rule allows a maximum of {0}.", [r.max_days]) : ""].filter(Boolean).join(" ") }] : []),
				...(r.needs_new_owner ? [{ fieldtype: "Link", fieldname: "to_user", label: __("New owner"), options: "User",
					description: __("{0} owns this task. Pick who owns it next before you approve.", [anant.esc(r.from_name || "")]),
					get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) }] : []),
				{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes"), description: __("Needed when you reject.") },
			],
		});
		d.fields_dict.summary.$wrapper.html(`<dl class="anant-summary">${rows
			.map(([k, v]) => `<dt>${anant.esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>`);
		const send = (approve, $b) => {
			const notes = d.get_value("notes");
			if (!approve && !(notes || "").trim()) {
				frappe.msgprint(__("Add notes so they know why it was rejected."));
				return;
			}
			const args = { name: r.name, approve: approve ? 1 : 0, notes };
			if (r.kind === "extension" && approve) {
				args.days = cint(d.get_value("days"));
				if (args.days < 1) return frappe.msgprint(__("Give at least 1 day."));
				if (r.max_days && !r.needs_higher_approval && frappe.session.user !== "Administrator" && args.days > r.max_days)
					return frappe.msgprint(__("Up to {0} days can be given.", [r.max_days]));
			}
			if (r.needs_new_owner) {
				args.to_user = d.get_value("to_user");
				if (approve && !args.to_user) return frappe.msgprint(__("Pick the new owner before you approve."));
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
					title: __("Fixes for {0}", [anant.esc(qa.name)]),
					size: "large",
					fields: [{ fieldtype: "HTML", fieldname: "rows" }],
				});
				const draw = () =>
					d.fields_dict.rows.$wrapper.html(
						qa.rows.length
							? `<div class="anant-table-wrap"><table class="table table-sm"><thead><tr><th>${__("Problem")}</th><th>${__("Who fixes it")}</th>
							<th>${__("What was done")}</th><th></th></tr></thead><tbody>${qa.rows
								.map((r) => `<tr data-row="${anant.esc(r.name)}"><td>${anant.esc(r.problem || "")}</td><td>${anant.esc(r.responsible_name || "")}</td>
								<td>${r.status === "Completed" ? anant.esc(r.resolution || "") : `<input type="text" class="form-control input-sm" data-resolution aria-label="${__("What was done")}">`}</td>
								<td>${r.status === "Completed" ? `<span class="indicator-pill green">${__("Fixed")}</span>`
									: `<button class="btn btn-xs btn-primary" data-fix>${__("Mark fixed")}</button>`}</td></tr>`)
								.join("")}</tbody></table></div>`
							: anant.ui.empty(__("No fixes listed on this corrective action."))
					);
				draw();
				d.fields_dict.rows.$wrapper.on("click", "[data-fix]", function () {
					const $tr = $(this).closest("tr");
					const resolution = $tr.find("[data-resolution]").val();
					if (!(resolution || "").trim()) return frappe.msgprint(__("Say what was done to fix it."));
					anant.call("task.complete_fix", { quality_action, row_name: $tr.data("row"), resolution }, $(this)).then((res) => {
						const row = qa.rows.find((x) => x.name === $tr.data("row"));
						row.status = "Completed";
						row.resolution = resolution;
						draw();
						frappe.show_alert({ message: res.status === "Completed" ? __("All fixes done") : __("Fix saved"), indicator: "green" });
						if (res.status === "Completed") { d.hide(); resolve(res); }
					});
				});
				d.onhide = () => resolve();
				d.show();
				if (!open.length) frappe.show_alert({ message: __("Every fix is already done."), indicator: "green" });
			})
	);

anant.dialogs.stop_work = (name) =>
	anant.dialogs._run(
		__("Stop work"),
		[{ fieldtype: "Small Text", fieldname: "reason", label: __("Why is work stopped?"), reqd: 1 }],
		__("Stop work"),
		"task.stop_work",
		(v) => ({ name, reason: v.reason }),
		{ done: __("Work stopped"),
			intro: __("The task cannot move on until a safety re-inspection passes. The team and the manager are told.") }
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
						label: __("Notes"), default: check.notes }],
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
						${safety ? `<td style="width: 16%"><select class="form-control input-sm" data-f="severity" aria-label="${__("How serious")}">
							${["", "Low", "Medium", "High", "Critical"].map((o) => `<option ${r.severity === o ? "selected" : ""} value="${o}">${__(o)}</option>`).join("")}
							</select></td>` : ""}
						<td><input type="text" class="form-control input-sm" data-f="remarks" value="${anant.esc(r.remarks || "")}"
							placeholder="${__("Remarks")}" aria-label="${__("Remarks")}"></td>
						<td><div class="anant-photo"><input type="hidden" data-f="photo" value="${anant.esc(r.photo || "")}">
							<span class="anant-photo-thumb">${anant.ui.safe_url(r.photo) ? `<a href="${anant.esc(r.photo)}" target="_blank" rel="noopener"><img src="${anant.esc(r.photo)}" alt="${__("Photo")}"></a>` : ""}</span>
							<label class="btn btn-xs btn-default anant-photo-btn">${r.photo ? __("Change") : __("Add photo")}
								<input type="file" accept="image/*" capture="environment" class="anant-visually-hidden" data-photo-input></label></div></td>
						<td class="anant-result">${r.result ? `<span class="indicator-pill ${r.result === "Pass" ? "green" : r.result === "Fail" ? "red" : "gray"}">${__(r.result)}</span>` : ""}</td>
					</tr>`
					)
					.join("");
				d.fields_dict.rows.$wrapper.html(`<div class="anant-table-wrap"><table class="table table-sm anant-check-table">
					<thead><tr><th>${__("Inspection point")}</th><th>${safety ? __("Answer") : __("Reading")}</th>
					${safety ? `<th>${__("How serious")}</th>` : ""}<th>${__("Remarks")}</th><th>${__("Photo")}</th><th>${__("Result")}</th></tr></thead>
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
						.catch(() => frappe.msgprint(__("The photo could not be uploaded. Try again.")))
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
				d.set_primary_action(__("Finish inspection"), () => send(1, d.get_primary_btn()));
				d.set_secondary_action_label(__("Save for later"));
				d.set_secondary_action(() => send(0, d.get_secondary_btn()));
				d.show();
			})
	);
