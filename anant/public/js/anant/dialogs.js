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
				const $btn = d.get_primary_btn();
				anant
					.call(method, build_args(values), $btn)
					.then((r) => {
						d.hide();
						frappe.show_alert({ message: opts.done || __("Saved"), indicator: "green" });
						resolve(r);
					})
					.catch(() => {});
			},
		});
		if (opts.intro) d.$body.prepend(`<p class="text-muted anant-dialog-intro">${opts.intro}</p>`);
		d.show();
	});

anant.dialogs.ask_for_time = (task, current_end) =>
	anant.dialogs._run(
		__("Ask for more time"),
		[
			{ fieldtype: "Date", fieldname: "new_end_date", label: __("New due date"), reqd: 1,
				description: current_end ? __("Now due {0}", [anant.ui.date(current_end)]) : "" },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Why do you need more time?"), reqd: 1 },
			{ fieldtype: "Attach", fieldname: "evidence", label: __("Evidence"),
				description: __("Add evidence such as delivery notes or photos") },
		],
		__("Send request"),
		"task.ask_for_time",
		(v) => ({ task, ...v }),
		{ done: __("Request sent"), intro: __("Your project manager approves first. Some companies add a second step.") }
	);

anant.dialogs.hand_over = (task) =>
	anant.dialogs._run(
		__("Hand over task"),
		[
			{ fieldtype: "Link", fieldname: "to_user", label: __("New owner"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("Why are you handing it over?"), reqd: 1 },
		],
		__("Send to new owner"),
		"task.hand_over",
		(v) => ({ task, handover_type: "Hand over", ...v }),
		{ done: __("Hand over sent"), intro: __("The new owner has to accept. Until then you stay the owner.") }
	);

anant.dialogs.leave = (task, is_owner, checklist) => {
	const fields = [];
	if (is_owner) {
		fields.push({ fieldtype: "Link", fieldname: "to_user", label: __("Who takes over?"), options: "User", reqd: 1,
			get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) });
	}
	fields.push({ fieldtype: "Small Text", fieldname: "reason", label: __("Why are you leaving this task?"), reqd: 1 });
	fields.push({ fieldtype: "Section Break", label: __("Before you leave") });
	(checklist || []).forEach((item, i) =>
		fields.push({ fieldtype: "Check", fieldname: "c" + i, label: item })
	);
	return anant.dialogs._run(
		__("Leave this task"),
		fields,
		__("Send request"),
		"task.hand_over",
		(v) => ({
			task,
			handover_type: "Leave this task",
			reason: v.reason,
			to_user: v.to_user,
			checklist: (checklist || []).map((item, i) => ({ item, done: v["c" + i] ? 1 : 0 })),
		}),
		{ done: __("Request sent") }
	);
};

// Ask someone to join a task. Opened from a task, `task` is set; from a screen (My Work, Team
// Board, Approvals) it is left out and the dialog starts with a task picker.
anant.dialogs.ask_for_help = (task, my_share, opts = {}) => {
	const fields = [];
	if (!task) {
		fields.push({ fieldtype: "Link", fieldname: "task", label: __("Task"), options: "Task", reqd: 1,
			get_query: () => ({ filters: { status: ["not in", ["Completed", "Cancelled", "Template"]] } }) });
	}
	fields.push(
		{ fieldtype: "Link", fieldname: "ask_user", label: __("Who do you want help from?"), options: "User", reqd: 1,
			get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
		{ fieldtype: "Link", fieldname: "department", label: __("Team"), options: "Department" },
		{ fieldtype: "Small Text", fieldname: "reason", label: __("What do you need help with?"), reqd: 1 },
		{ fieldtype: "Percent", fieldname: "share_offered", label: __("Share of work to offer"), default: 0,
			description: task
				? __("Taken from your share ({0}%) if they accept.", [my_share || 0])
				: __("Taken from your share on the task (or the owner's, if you are a manager not on the team).") }
	);
	return anant.dialogs._run(
		__("Ask for help"),
		fields,
		__("Send request"),
		"task.ask_for_help",
		(v) => ({ ...v, task: task || v.task }),
		{ done: __("Help request sent"),
			intro: __("If they accept, they join the task team and the shares are adjusted. Someone who cannot see the project yet needs a manager's approval first.") }
	);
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
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes for the project manager") }],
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
			title: __("Manager's decision"),
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes for the task team") }],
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

anant.dialogs.answer = (method, name, title, yes = __("Accept"), no = __("Decline")) =>
	new Promise((resolve) => {
		const d = new frappe.ui.Dialog({
			title,
			fields: [{ fieldtype: "Small Text", fieldname: "notes", label: __("Notes") }],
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
	help: { label: __("Help request"), color: "green", method: "task.decide_help" },
	help_info: { label: __("Help request"), color: "green", method: null },
};
anant.approval_kind = (r) => KIND[r.kind] || { label: r.kind, color: "gray", method: null };

anant.approval_detail = (r) => {
	if (r.kind === "extension") {
		const step = __("Step {0}: {1}", [String(r.step || "").replace(/\s/g, ""), r.step_label || __("Project manager")]);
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
			rows.push([__("Step"), `${anant.esc(r.step || "")} · ${anant.esc(r.step_label || "")}`]);
		}
		if (r.kind === "handover" || r.kind === "leave") {
			rows.push([r.kind === "leave" ? __("Who takes over") : __("New owner"),
				r.to_user ? `${anant.ui.avatar(r.to_user)} ${anant.esc(r.to_name || "")}` : __("No one: their share goes back to the owner")]);
			if ((r.checklist || []).length) {
				rows.push([__("Exit checklist"), `<ul class="anant-checklist">${r.checklist
					.map((i) => `<li>${i.done ? "✓" : "✗"} ${anant.esc(i.item)}</li>`).join("")}</ul>`]);
			}
		}
		if (r.kind === "help") {
			rows.push([__("Asked to help"), `${anant.ui.avatar(r.to_user)} ${anant.esc(r.to_name || "")}`]);
			rows.push([__("Share offered"), `${r.share_offered || 0}%`]);
			rows.push(["", `<span class="text-muted small">${__("{0} cannot see this project yet. Approving lets them see this task and its project.", [anant.esc(r.to_name || "")])}</span>`]);
		}
		if (r.reason) rows.push([__("Reason"), `<div class="anant-summary-reason">${anant.esc(r.reason)}</div>`]);
		const url = anant.ui.safe_url(r.evidence);
		if (url) rows.push([__("Evidence"), `<a href="${anant.esc(url)}" target="_blank" rel="noopener noreferrer">${__("Open evidence")}</a>`]);
		const d = new frappe.ui.Dialog({
			title: __("{0}: your decision", [kind.label]),
			size: "large",
			fields: [
				{ fieldtype: "HTML", fieldname: "summary" },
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
			anant.call(kind.method, { name: r.name, approve: approve ? 1 : 0, notes }, $b).then((res) => {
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
					title: __("Fixes for {0}", [qa.name]),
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
			intro: __("The task cannot move on until a safety re-check passes. The team and the manager are told.") }
	);

// Record a quality or safety check: one row per check point.
anant.dialogs.record_check = (doctype, name) =>
	anant.get("task.check_detail", { doctype, name }).then(
		(check) =>
			new Promise((resolve) => {
				const safety = doctype === "Anant Safety Check";
				const d = new frappe.ui.Dialog({
					title: `${check.template} · ${check.task_subject || check.task}`,
					size: "large",
					fields: [{ fieldtype: "HTML", fieldname: "rows" }, { fieldtype: "Small Text", fieldname: "notes",
						label: __("Notes"), default: check.notes }],
				});
				const answer_input = (r) => {
					if (r.answer_type === "Reading") {
						return `<input type="text" class="form-control input-sm" data-f="reading" value="${anant.esc(r.reading || "")}"
							placeholder="${r.min_value || r.max_value ? `${r.min_value ?? ""} – ${r.max_value || ""} ${anant.esc(r.unit || "")}` : anant.esc(r.expected_value || "")}"
							aria-label="${anant.esc(r.check_point)}">`;
					}
					const opts = r.answer_type === "Safe or not safe" ? ["Safe", "Not safe", "N/A"] : ["Yes", "No", "N/A"];
					return `<select class="form-control input-sm" data-f="reading" aria-label="${anant.esc(r.check_point)}">
						<option value=""></option>${opts
							.map((o) => `<option value="${o}" ${r.reading === o ? "selected" : ""}>${__(o)}</option>`)
							.join("")}</select>`;
				};
				const rows = check.readings
					.map(
						(r) => `<tr data-idx="${r.idx}">
						<td>${anant.esc(r.check_point)}${r.required ? "" : ` <span class="text-muted">(${__("optional")})</span>`}
							<div class="text-muted small">${r.expected_value ? __("Expected") + ": " + anant.esc(r.expected_value) : ""}</div></td>
						<td style="width: 30%">${answer_input(r)}</td>
						${safety ? `<td style="width: 16%"><select class="form-control input-sm" data-f="severity" aria-label="${__("How serious")}">
							${["", "Low", "Medium", "High", "Critical"].map((o) => `<option ${r.severity === o ? "selected" : ""} value="${o}">${__(o)}</option>`).join("")}
							</select></td>` : ""}
						<td><input type="text" class="form-control input-sm" data-f="remarks" value="${anant.esc(r.remarks || "")}"
							placeholder="${__("Remarks")}" aria-label="${__("Remarks")}"></td>
						<td><div class="anant-photo"><input type="hidden" data-f="photo" value="${anant.esc(r.photo || "")}">
							<span class="anant-photo-thumb">${anant.ui.safe_url(r.photo) ? `<a href="${anant.esc(r.photo)}" target="_blank" rel="noopener"><img src="${anant.esc(r.photo)}" alt="${__("Photo")}"></a>` : ""}</span>
							<button type="button" class="btn btn-xs btn-default" data-photo>${r.photo ? __("Change") : __("Add photo")}</button></div></td>
						<td class="anant-result">${r.result ? `<span class="indicator-pill ${r.result === "Pass" ? "green" : r.result === "Fail" ? "red" : "gray"}">${__(r.result)}</span>` : ""}</td>
					</tr>`
					)
					.join("");
				d.fields_dict.rows.$wrapper.html(`<div class="anant-table-wrap"><table class="table table-sm anant-check-table">
					<thead><tr><th>${__("Check point")}</th><th>${safety ? __("Answer") : __("Reading")}</th>
					${safety ? `<th>${__("How serious")}</th>` : ""}<th>${__("Remarks")}</th><th>${__("Photo")}</th><th>${__("Result")}</th></tr></thead>
					<tbody>${rows}</tbody></table></div>`);
				d.fields_dict.rows.$wrapper.on("click", "[data-photo]", function () {
					const $cell = $(this).closest(".anant-photo");
					new frappe.ui.FileUploader({
						doctype,
						docname: name,
						allow_multiple: false,
						restrictions: { allowed_file_types: ["image/*"] },
						on_success: (file) => {
							const url = file.file_url;
							$cell.find("[data-f=photo]").val(url);
							if (anant.ui.safe_url(url)) {
								$cell.find(".anant-photo-thumb").html(`<a href="${anant.esc(url)}" target="_blank" rel="noopener"><img src="${anant.esc(url)}" alt="${__("Photo")}"></a>`);
							}
							$cell.find("[data-photo]").text(__("Change"));
						},
					});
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
							frappe.show_alert({ message: finish ? __("Check {0}", [__(r.status)]) : __("Saved"),
								indicator: r.status === "Failed" ? "red" : "green" });
							resolve(r);
						});
				d.set_primary_action(__("Finish check"), () => send(1, d.get_primary_btn()));
				d.set_secondary_action_label(__("Save for later"));
				d.set_secondary_action(() => send(0, d.get_secondary_btn()));
				d.show();
			})
	);
