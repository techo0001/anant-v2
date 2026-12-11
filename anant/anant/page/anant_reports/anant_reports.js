// Reports: home for viewers. Tasks by state, delays, first-pass yield, cycle time, rework and checks,
// with a date range and a download (CSV, Excel or PDF) of what is on screen.
anant.ui.register("anant-reports", __("Reports"), (page) => {
	const filters = { project: null, from_date: null, to_date: null };
	const field = (fieldtype, fieldname, label, options) => {
		const control = page.add_field({
			fieldtype, fieldname, label, options,
			change: () => {
				const v = control.get_value() || null;
				if (v === filters[fieldname]) return;
				filters[fieldname] = v;
				render();
			},
		});
		return control;
	};
	field("Link", "project", __("Project"), "Project");
	field("Date", "from_date", __("From"));
	field("Date", "to_date", __("To"));
	let last = null;
	page.add_inner_button(__("CSV"), () => { if (last) download(last, "csv"); }, __("Download"));
	page.add_inner_button(__("Excel"), () => { if (last) download(last, "xlsx"); }, __("Download"));
	page.add_inner_button(__("PDF"), () => { if (last) download(last, "pdf"); }, __("Download"));

	// Horizontal bars drawn as inline SVG (no chart library): label, bar, value.
	const bars = (rows, tone = "") => {
		if (!rows.length) return "";
		const max = Math.max(1, ...rows.map((r) => Number(r.value) || 0));
		return `<div class="anant-bars">${rows
			.map((r) => {
				const w = Math.max(0, Math.round(((Number(r.value) || 0) / max) * 1000) / 10);
				return `<div class="anant-bar-row ${r.tone || tone}"><div class="anant-bar-label" title="${anant.esc(r.title || r.label_text || "")}">${r.label}</div>
					<svg viewBox="0 0 100 12" preserveAspectRatio="none" role="img" aria-label="${anant.esc(String(r.value_text ?? r.value))}">
						<rect class="anant-bar-bg" x="0" y="0" width="100" height="12" rx="3"></rect>
						<rect class="anant-bar-fg" x="0" y="0" width="${w}" height="12" rx="3"></rect></svg>
					<div class="anant-bar-value">${anant.esc(String(r.value_text ?? r.value))}</div></div>`;
			})
			.join("")}</div>`;
	};
	const pct = (v) => (v == null ? "–" : `${v}%`);
	const hours = (h) => (h >= 48 ? __("{0} days", [Math.round((h / 24) * 10) / 10]) : __("{0} h", [h]));

	const render = () =>
		anant.ui.load(page, "home.reports", filters, (d) => {
			last = d;
			// the workflow's own states, in workflow order and colours
			const states = d.states || [];
			const state_counts = d.state_counts || {};
			const state_names = Object.keys(state_counts);
			const tone = (name) => "tone-color-" + ((anant.ui.state_meta(name, states) || {}).color || "gray");
			const stage_bars = state_names.length
				? bars(state_names.map((n) => ({ label: anant.ui.state_pill(n, states), label_text: __(n), value: state_counts[n] || 0, tone: tone(n) })))
				: bars(anant.STAGES.map((s) => ({ label: anant.ui.pill(s.key), label_text: __(s.key), value: d.stage_counts[s.key] || 0, tone: "tone-" + s.css })));
			const done_count = states.filter((m) => m.is_closed && !m.is_cancelled).reduce((n, m) => n + (state_counts[m.name] || 0), 0);
			const fp = d.first_pass || {};
			const cycle = d.state_cycle_time || {};
			const cycle_rows = Object.keys(cycle)
				.map((s) => ({ label: anant.ui.state_pill(s, states), label_text: __(s), value: cycle[s].avg_hours, value_text: hours(cycle[s].avg_hours),
					tone: tone(s) }));
			const failing = (d.failing_points || []).map((f) => ({ label: anant.esc(f.check_point), label_text: f.check_point, value: f.failures, tone: "tone-cn" }));
			const rework = (d.rework_by_project || []).filter((p) => p.reworks).map((p) => ({ label: anant.esc(p.project), label_text: p.project,
				value: p.reworks, value_text: `${p.reworks} · ${__("avg {0} rounds", [p.avg_rounds])}`, tone: "tone-cn" }));
			const check_cell = (kind) => {
				const c = d.checks[kind] || {};
				return `${__(kind)}: ${__("{0} passed, {1} failed, {2} re-inspected, {3} waived, {4} postponed",
					[c.Passed || 0, c.Failed || 0, c["Re-inspected"] || 0, c.Waived || 0, c.Postponed || 0])}`;
			};
			page.$body.html(`
				${anant.ui.cards([
					{ key: "tasks", label: __("Tasks"), value: d.total },
					{ key: "done", label: __("Done"), value: states.length ? done_count : d.stage_counts["Done"] || 0 },
					{ key: "late", label: __("Late"), value: d.delays.length, tone: d.delays.length ? "late" : "" },
					{ key: "fpy_review", label: __("First-pass yield (reviews)"), value: pct(fp.percent) },
					{ key: "fpy_inspection", label: __("First-pass yield (inspections)"), value: pct(fp.checks_percent) },
				])}
				<div class="anant-report-details"></div>
				<div class="anant-grid-2"><div>
					${anant.ui.section(__("Tasks by state"), stage_bars)}
					${anant.ui.section(__("Average time in each state"), cycle_rows.length ? bars(cycle_rows)
						: anant.ui.empty(__("Not enough state changes yet.")))}
					${anant.ui.section(__("Late tasks"), d.delays.length ? anant.ui.scroll(`<div class="anant-rows">${d.delays.map((t) => `
						<div class="anant-row anant-row-3">
						<div>${anant.ui.task_link(t.name, t.subject)}<div class="anant-row-sub">${anant.esc(t.project || "")} · ${anant.esc(t.owner_name || "")}</div></div>
						<div class="anant-row-due is-late">${__("{0} days late", [t.days_late])}</div><div>${anant.ui.state_pill(t.display_state || t.anant_stage, states)}</div></div>`).join("")}</div>`)
						: anant.ui.empty(__("Nothing is late.")))}
				</div><div>
					${anant.ui.section(__("First-pass yield"), `<p class="anant-item-meta">${__(
						"{0} of {1} reviewed tasks were approved without being sent back. {2} of {3} first inspections passed.",
						[fp.first_pass || 0, fp.reviewed || 0, fp.checks_passed || 0, fp.checks_total || 0])}</p>`)}
					${anant.ui.section(__("Rework by project"), rework.length ? bars(rework) : anant.ui.empty(__("No rework.")))}
					${anant.ui.section(__("Top failing inspection points"), failing.length ? bars(failing) : anant.ui.empty(__("No failed inspection points.")))}
					${anant.ui.section(__("By project"), d.by_project.length ? `<div class="anant-table-wrap"><table class="table table-sm"><thead><tr><th>${__("Project")}</th>
						<th class="text-right">${__("Open")}</th><th class="text-right">${__("Done")}</th><th class="text-right">${__("Late")}</th>
						<th class="text-right">${__("Rework")}</th></tr></thead><tbody>
						${d.by_project.map((p) => `<tr><td>${anant.esc(p.project)}</td><td class="text-right">${p.open}</td><td class="text-right">${p.done}</td>
						<td class="text-right ${p.overdue ? "text-danger" : ""}">${p.overdue}</td><td class="text-right">${p.reworks || 0}</td></tr>`).join("")}</tbody></table></div>` : anant.ui.empty(__("No projects yet.")))}
					${anant.ui.section(__("Review rounds per task"), d.review_rounds.length ? d.review_rounds.map((r) =>
						`<div class="anant-item-meta">${__("{0} round(s): {1} task(s)", [r.rounds, r.tasks])}</div>`).join("") : anant.ui.empty(__("No reviews yet.")))}
					${anant.ui.section(__("Inspection results"), `<div class="anant-item-meta">${check_cell("Quality")}</div><div class="anant-item-meta">${check_cell("Safety")}</div>`)}
				</div></div>`);
			anant.ui.bind_cards(page.$body.find(".anant-number-cards"), (key) => show_details(d, key));
		});

	// Clicking a number card lists the tasks it counts, under the cards, newest first.
	const CARDS = {
		tasks: { title: __("All tasks"), test: () => true },
		done: { title: __("Done"), test: (t) => t.done },
		late: { title: __("Late tasks"), test: (t) => t.late },
		fpy_review: { title: __("Reviewed tasks"), test: (t) => t.reviewed },
		fpy_inspection: { title: __("Tasks with inspections"), test: (t) => t.first_inspections > 0 },
	};
	const detail_note = (key, t) => {
		if (key === "late") return `<div class="anant-row-due is-late">${__("{0} days late", [t.days_late])}</div>`;
		if (key === "fpy_review")
			return t.first_pass
				? `<span class="indicator-pill green anant-pill">${__("Approved first time")}</span>`
				: `<span class="indicator-pill orange anant-pill">${__("Sent back")}</span>`;
		if (key === "fpy_inspection")
			return `<span class="indicator-pill ${t.first_inspections_passed === t.first_inspections ? "green" : "orange"} anant-pill">${__(
				"{0} of {1} passed first time", [t.first_inspections_passed, t.first_inspections])}</span>`;
		return "";
	};
	const show_details = (d, key) => {
		const card = CARDS[key];
		const $box = page.$body.find(".anant-report-details");
		if (!card) return $box.empty();
		const rows = (d.task_rows || []).filter(card.test);
		const list = rows.length
			? anant.ui.scroll(`<div class="anant-rows">${rows.map((t) => `<div class="anant-row anant-row-3">
				<div>${anant.ui.task_link(t.name, t.subject)}<div class="anant-row-sub">${anant.esc(t.project || "")}${t.owner_name ? " · " + anant.esc(t.owner_name) : ""}</div></div>
				<div>${detail_note(key, t)}</div><div>${anant.ui.state_pill(t.display_state || t.anant_stage, d.states || [])}</div></div>`).join("")}</div>`)
			: anant.ui.empty(__("No tasks here."));
		$box.html(anant.ui.section(`${card.title} (${rows.length})`, list,
			`<button class="btn btn-xs btn-link" data-close-details>${__("Close")}</button>`));
		$box.find("[data-close-details]").on("click", () => $box.empty());
		$box[0].scrollIntoView({ behavior: "smooth", block: "start" });
	};

	// One file with a section per table, from the figures on screen. CSV is built in the browser;
	// Excel and PDF are made on the server from the same rows.
	const download = (d, fmt) => {
		const rows = [];
		const range = [filters.project || __("All projects"), filters.from_date || "", filters.to_date || ""];
		rows.push([__("Anant report"), ...range], []);
		rows.push([__("State"), __("Tasks")]);
		Object.entries(d.state_counts || {}).forEach(([s, n]) => rows.push([s, n]));
		const fp = d.first_pass || {};
		rows.push([], [__("First-pass yield"), __("Count"), __("Of"), __("Percent")]);
		rows.push([__("Reviews"), fp.first_pass || 0, fp.reviewed || 0, fp.percent ?? ""]);
		rows.push([__("Inspections"), fp.checks_passed || 0, fp.checks_total || 0, fp.checks_percent ?? ""]);
		rows.push([], [__("State"), __("Average hours"), __("Stays counted")]);
		Object.entries(d.state_cycle_time || {}).forEach(([s, c]) => rows.push([s, c.avg_hours, c.stays]));
		rows.push([], [__("Project"), __("Open"), __("Done"), __("Late"), __("Rework"), __("Average review rounds")]);
		d.by_project.forEach((p) => rows.push([p.project, p.open, p.done, p.overdue, p.reworks || 0, p.avg_rounds || 0]));
		rows.push([], [__("Inspection point"), __("Failures")]);
		(d.failing_points || []).forEach((f) => rows.push([f.check_point, f.failures]));
		rows.push([], [__("Late task"), __("Subject"), __("Project"), __("Owner"), __("Days late"), __("State")]);
		d.delays.forEach((t) => rows.push([t.name, t.subject, t.project || "", t.owner_name || "", t.days_late, t.display_state || t.anant_stage]));
		if (fmt !== "csv") {
			open_url_post("/api/method/anant.api.home.export_report", { rows: JSON.stringify(rows), fmt });
			return;
		}
		const cell = (v) => {
			let s = v == null ? "" : String(v);
			if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // keep spreadsheet apps from running it as a formula
			return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
		};
		const csv = "\uFEFF" + rows.map((r) => r.map(cell).join(",")).join("\r\n");
		const a = document.createElement("a");
		a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
		a.download = `anant-report-${frappe.datetime.get_today()}.csv`;
		document.body.appendChild(a);
		a.click();
		setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
	};
	return render;
});
