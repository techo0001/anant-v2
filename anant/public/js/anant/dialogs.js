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

anant.dialogs.ask_for_help = (task, my_share) =>
	anant.dialogs._run(
		__("Ask for help"),
		[
			{ fieldtype: "Link", fieldname: "ask_user", label: __("Who do you want help from?"), options: "User", reqd: 1,
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }) },
			{ fieldtype: "Link", fieldname: "department", label: __("Team"), options: "Department" },
			{ fieldtype: "Small Text", fieldname: "reason", label: __("What do you need help with?"), reqd: 1 },
			{ fieldtype: "Percent", fieldname: "share_offered", label: __("Share of work to offer"), default: 0,
				description: __("Taken from your share ({0}%) if they accept.", [my_share || 0]) },
		],
		__("Send request"),
		"task.ask_for_help",
		(v) => ({ task, ...v }),
		{ done: __("Help request sent"),
			intro: __("If they accept, they join the task team and the shares are adjusted. Your manager is told.") }
	);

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
							placeholder="${r.min_value || r.max_value ? `${r.min_value || ""} – ${r.max_value || ""} ${anant.esc(r.unit || "")}` : anant.esc(r.expected_value || "")}"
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
						<td class="anant-result">${r.result ? `<span class="indicator-pill ${r.result === "Pass" ? "green" : r.result === "Fail" ? "red" : "gray"}">${__(r.result)}</span>` : ""}</td>
					</tr>`
					)
					.join("");
				d.fields_dict.rows.$wrapper.html(`<table class="table table-sm anant-check-table">
					<thead><tr><th>${__("Check point")}</th><th>${safety ? __("Answer") : __("Reading")}</th>
					${safety ? `<th>${__("How serious")}</th>` : ""}<th>${__("Remarks")}</th><th>${__("Result")}</th></tr></thead>
					<tbody>${rows}</tbody></table>`);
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
