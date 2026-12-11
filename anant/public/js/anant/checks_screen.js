// Shared by the Quality checks and Safety checks screens. Each kind keeps its own records, duty and words.
frappe.provide("anant.checks");

anant.checks.screen = (page, kind) => {
	const safety = kind === "Safety";
	const doctype = safety ? "Anant Safety Inspection" : "Anant Quality Inspection";
	// project managers and the quality / safety manager see every open check by default;
	// inspectors see their own
	const manager = anant.has_duty("DECIDE") || anant.has_duty(safety ? "MANAGE_SAFETY" : "MANAGE_QUALITY");
	const can_stop = anant.has_duty("SAFETY") || anant.has_duty("MANAGE_SAFETY");
	// anyone with the duty carries out any open check on the projects they can see
	const everyone = 1;
	// a check always belongs to a task: pick the task and one of this kind's templates
	if (manager)
		page.set_primary_action(__("New inspection"), () =>
			anant.get("task.check_templates").then((templates) => {
				const mine = templates.filter((t) => t.check_type === kind);
				if (!mine.length) return frappe.msgprint(__("There are no inspection templates you can add. Add one in Anant Setup."));
				frappe.prompt(
					[
						{ fieldtype: "Link", fieldname: "task", label: __("Task"), options: "Task", reqd: 1 },
						{ fieldtype: "Select", fieldname: "template", label: __("Inspection"), reqd: 1,
							options: mine.map((t) => ({ value: t.name, label: t.name })) },
					],
					(v) => anant.call("task.add_check", v).then(render),
					safety ? __("New safety inspection") : __("New quality inspection"),
					__("Add")
				);
			}), "add");

	anant.ui.out_of_office_button(page, () => render());
	const render = () =>
		anant.ui.load(page, "task.check_list", { kind, everyone }, (d) => {
			const due_today = d.open.filter((c) => c.due_today || c.overdue);
			const later = d.open.filter((c) => !(c.due_today || c.overdue));
			const how = d.templates
				? ""
				: `<div class="anant-banner" role="note">
					<p><b>${safety ? __("No safety inspection templates yet.") : __("No quality inspection templates yet.")}</b>
					${__("Inspections are made from templates. Add a template with its inspection points, then a project manager adds it to a task (Task form, Reviews and inspections), or a template rule adds it on its own. The inspection opens when the task reaches a workflow step that needs inspections, and the inspector records it here.")}</p>
					<button class="btn btn-default btn-sm" data-act="new-template">${__("Add a template")}</button>
					${anant.has_duty("SETUP") ? `<button class="btn btn-default btn-sm" data-act="samples">${__("Load sample templates")}</button>` : ""}
				</div>`;
			page.$body.html(`
				${how}
				${safety && d.stopped.length ? `<div class="anant-banner is-red" role="alert">${__("Work is stopped on {0} task(s).", [d.stopped.length])}</div>` : ""}
				${anant.ui.cards([
					{ label: __("Due today or late"), value: due_today.length, tone: due_today.some((c) => c.overdue) ? "late" : "" },
					{ label: __("Coming up"), value: later.length },
					{ label: safety ? __("Open safety actions") : __("Open quality actions"), value: d.actions.length },
				].concat(manager ? [{ label: __("Planned"), value: d.planned.length }] : []).concat(safety ? [{ label: __("Tasks stopped"), value: d.stopped.length, tone: d.stopped.length ? "late" : "" }] : []))}
				<div class="anant-grid-2"><div>
					${anant.ui.section(__("Due today"), anant.ui.scroll(list(due_today, __("Nothing due today."))))}
					${anant.ui.section(__("Coming up"), anant.ui.scroll(list(later, everyone ? __("No other open inspections.") : __("No other inspections assigned to you."))))}
					${anant.ui.section(__("Recent results"), anant.ui.scroll(recent(d.recent)))}
				</div><div>
					${manager ? anant.ui.section(__("Planned"), anant.ui.scroll(planned(d.planned))) : ""}
					${safety ? anant.ui.section(__("Stopped tasks"), anant.ui.scroll(stopped(d.stopped))) : ""}
					${anant.ui.section(safety ? __("Open safety actions") : __("Open quality actions"), anant.ui.scroll(actions(d.actions)))}
				</div></div>`);
			page.$body.find("[data-act]").on("click", function () {
				const $b = $(this);
				const name = $b.data("name");
				const act = $b.data("act");
				if (act === "new-template") return frappe.new_doc("Anant Inspection Template", { check_type: kind });
				if (act === "samples")
					return anant.call("setup.load_sample_templates", {}, $b).then((made) => {
						frappe.show_alert({ message: __("{0} sample templates added.", [made.length]), indicator: "green" });
						render();
					});
				if (act === "record") return anant.dialogs.record_check(doctype, name).then(render);
				if (act === "stop") return anant.dialogs.stop_work(name).then(render);
				if (act === "open")
					return anant.call("task.open_check_now", { doctype, name }, $b).then((r) => {
						frappe.show_alert({ message: __("Inspection opened. Anyone with the inspection duty can record it now."), indicator: "green" }, 7);
						render();
					});
				if (act === "postpone") return anant.dialogs.postpone_check(doctype, name).then(render);
				if (act === "waive") return anant.dialogs.waive_check(doctype, name).then(render);
				if (act === "fixes") return anant.dialogs.fixes(name).then(render);
				if (act === "assign")
					return anant.get("task.inspector_options", { doctype, name }).then((opts) => {
						if (!opts.length) return frappe.msgprint(__("No one with this duty can see the project."));
						frappe.prompt(
							[
								{ fieldtype: "Select", fieldname: "inspector", label: __("Person"), reqd: 1,
									options: opts.map((o) => ({ value: o.user, label: o.name })) },
								{ fieldtype: "Date", fieldname: "due_date", label: __("Due") },
							],
							(v) => anant.call("task.assign_check", { doctype, name, ...v }).then(render),
							__("Who carries out this inspection?"),
							__("Save")
						);
					});
				if (act === "recheck") return anant.call("task.recheck", { doctype, name }, $b).then(render);
				if (act === "action")
					return anant.call("task.corrective_action", { doctype, name }, $b).then((r) => frappe.set_route("Form", "Quality Action", r.name));
			});
		});

	const list = (rows, empty) =>
		rows.length
			? rows
					.map((c) => `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title">${anant.esc(c.template)} ${c.recheck_of ? `<span class="indicator-pill orange">${__("Re-inspection")}</span>` : ""}
					${c.stop_work ? `<span class="indicator-pill red">${__("Work stopped")}</span>` : ""}
					${c.status === "Postponed" ? `<span class="indicator-pill orange">${c.postponed_until ? __("Postponed to {0}", [anant.ui.date(c.postponed_until)]) : __("Postponed")}</span>` : ""}
					${anant.ui.age_pill(c)}</div>
					<div class="anant-item-meta">${anant.ui.task_link(c.task, c.task_subject)} · ${anant.esc(c.project || "")}
					${c.due_date ? ` · <span class="${c.overdue ? "text-danger" : ""}">${__("Due {0}", [anant.ui.date(c.due_date)])}</span>` : ""}
					${c.on_own_task ? ` · <span class="text-muted">${__("You are on this task, so someone else records it")}</span>` : ""}</div></div>
					<div class="anant-item-actions">
						${c.can_record ? `<button class="btn btn-xs btn-primary" data-act="record" data-name="${anant.esc(c.name)}">${safety ? __("Answer") : __("Record readings")}</button>` : ""}
						${manager ? `<button class="btn btn-xs btn-default" data-act="assign" data-name="${anant.esc(c.name)}">${__("Reassign")}</button>` : ""}
						${(manager || c.can_record) && c.status === "Open" ? `<button class="btn btn-xs btn-default" data-act="postpone" data-name="${anant.esc(c.name)}">${__("Postpone")}</button>` : ""}
						${manager ? `<button class="btn btn-xs btn-default" data-act="waive" data-name="${anant.esc(c.name)}">${__("Waive")}</button>` : ""}
						${safety && !c.stop_work && can_stop ? `<button class="btn btn-xs btn-danger" data-act="stop" data-name="${anant.esc(c.name)}">${__("Stop work")}</button>` : ""}
					</div></div>`)
					.join("")
			: anant.ui.empty(empty);

	const planned = (rows) =>
		rows.length
			? `<p class="text-muted small">${__("These open by themselves when the task reaches its inspection step (or is put up for review when no workflow is used). Open one now if it can't wait.")}</p>` +
				rows.map((c) => `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title">${anant.esc(c.template)}</div>
					<div class="anant-item-meta">${anant.ui.task_link(c.task, c.task_subject)} · ${anant.esc(c.project || "")}</div></div>
					<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-act="open" data-name="${anant.esc(c.name)}">${__("Open now")}</button></div></div>`).join("")
			: anant.ui.empty(__("No planned inspections."));

	const recent = (rows) =>
		rows.length
			? rows
					.map((c) => `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title"><a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(c.name)}">${anant.esc(c.template)}</a>
					<span class="indicator-pill ${c.status === "Failed" ? "red" : c.status === "Waived" ? "gray" : "green"}">${__(c.status)}</span></div>
					<div class="anant-item-meta">${anant.ui.task_link(c.task, c.task_subject)} · ${anant.ui.ago(c.checked_on)}</div></div>
					<div class="anant-item-actions"><a class="btn btn-xs btn-default" target="_blank" rel="noopener"
						href="${anant.ui.certificate_url({ doctype, name: c.name })}">${__("Print PDF")}</a>${
						c.status === "Failed" && !c.on_own_task
							? `${c.recheck_open ? `<span class="text-muted small">${__("Re-inspection open")}</span>` : `<button class="btn btn-xs btn-default" data-act="recheck" data-name="${anant.esc(c.name)}">${__("Re-inspect")}</button>`}
							${c.quality_action ? `<a class="btn btn-xs btn-default" href="/app/quality-action/${encodeURIComponent(c.quality_action)}">${__("Corrective action")}</a>`
								: `<button class="btn btn-xs btn-default" data-act="action" data-name="${anant.esc(c.name)}">${__("Raise corrective action")}</button>`}
							${safety && !c.stop_work && can_stop ? `<button class="btn btn-xs btn-danger" data-act="stop" data-name="${anant.esc(c.name)}">${__("Stop work")}</button>` : ""}`
							: ""
					}</div></div>`)
					.join("")
			: anant.ui.empty(__("No results yet."));

	// a stopped check is answered (open), or re-checked and fixed (failed); the re-check passing
	// lifts the stop
	const can_follow = anant.has_duty("SAFETY") || anant.has_duty("MANAGE_SAFETY") || anant.has_duty("DECIDE");
	const stopped_actions = (s) => {
		const b = [];
		if (s.on_own_task) return `<span class="text-muted small">${__("You are on this task, so someone else follows it up")}</span>`;
		const n = anant.esc(s.name);
		if (["Open", "Postponed"].includes(s.status) && (anant.has_duty("SAFETY") || anant.has_duty("MANAGE_SAFETY")))
			b.push(`<button class="btn btn-xs btn-primary" data-act="record" data-name="${n}">${__("Answer")}</button>`);
		if (s.status === "Failed" && can_follow && !s.recheck_open)
			b.push(`<button class="btn btn-xs btn-primary" data-act="recheck" data-name="${n}">${__("Re-inspect")}</button>`);
		if (s.status === "Failed" && can_follow)
			b.push(s.quality_action
				? `<a class="btn btn-xs btn-default" href="/app/quality-action/${encodeURIComponent(s.quality_action)}">${__("Corrective action")}</a>`
				: `<button class="btn btn-xs btn-default" data-act="action" data-name="${n}">${__("Raise corrective action")}</button>`);
		return b.join("");
	};
	const stopped = (rows) =>
		rows.length
			? rows
					.map((s) => `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title">${anant.ui.task_link(s.task, s.task_subject)} · ${anant.esc(s.template || "")}
						<span class="indicator-pill ${s.status === "Failed" ? "red" : "orange"}">${__(s.status || "")}</span></div>
					<div class="anant-quote">${anant.esc(s.stop_work_reason || "")}</div>
					<div class="anant-item-meta">${anant.ui.ago(s.stopped_on)}${s.recheck_open ? " · " + __("Re-inspection open") : ""}</div></div>
					<div class="anant-item-actions">${stopped_actions(s)}</div></div>`)
					.join("")
			: anant.ui.empty(__("No work is stopped."));

	const actions = (rows) =>
		rows.length
			? rows
					.map((a) => `<div class="anant-item"><div class="anant-item-main">
					<div class="anant-item-title"><a href="/app/quality-action/${encodeURIComponent(a.name)}">${anant.esc(a.name)}</a></div>
					<div class="anant-item-meta">${a.anant_task ? anant.ui.task_link(a.anant_task, a.anant_task) : ""} · ${anant.ui.date(a.date)}</div></div>
					<div class="anant-item-actions"><button class="btn btn-xs btn-default" data-act="fixes" data-name="${anant.esc(a.name)}">${__("Mark fixes done")}</button></div></div>`)
					.join("")
			: anant.ui.empty(__("No open corrective actions."));
	return render;
};
