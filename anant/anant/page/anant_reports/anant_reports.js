// Reports: home for viewers. Tasks by stage, delays, review rounds and check results.
anant.ui.register("anant-reports", __("Reports"), (page) => {
	const filters = { project: null };
	const project = page.add_field({
		fieldtype: "Link", fieldname: "project", label: __("Project"), options: "Project",
		change: () => { filters.project = project.get_value() || null; render(); },
	});
	const render = () =>
		anant.ui.load(page, "home.reports", filters, (d) => {
			const max = Math.max(1, ...Object.values(d.stage_counts));
			const bars = anant.STAGES.map((s) => {
				const n = d.stage_counts[s.key] || 0;
				return `<div class="anant-row" style="grid-template-columns: 140px minmax(0,1fr) 48px">
					<div>${anant.ui.pill(s.key)}</div>
					<div class="anant-track-seg is-${s.css}"><span class="anant-track-bar" style="width:${(n / max) * 100}%"></span></div>
					<div class="text-right" style="font-variant-numeric: tabular-nums">${n}</div></div>`;
			}).join("");
			const check_cell = (kind) => {
				const c = d.checks[kind] || {};
				return `${__(kind)}: ${__("{0} passed, {1} failed, {2} re-checked", [c.Passed || 0, c.Failed || 0, c["Re-checked"] || 0])}`;
			};
			page.$body.html(`
				${anant.ui.cards([
					{ label: __("Tasks"), value: d.total },
					{ label: __("Done"), value: d.stage_counts["Done"] || 0 },
					{ label: __("Late"), value: d.delays.length, tone: d.delays.length ? "late" : "" },
				])}
				<div class="anant-grid-2"><div>
					${anant.ui.section(__("Tasks by stage"), `<div class="anant-rows">${bars}</div>`)}
					${anant.ui.section(__("Late tasks"), d.delays.length ? anant.ui.scroll(`<div class="anant-rows">${d.delays.map((t) => `
						<div class="anant-row" style="grid-template-columns: minmax(0,1fr) auto auto">
						<div>${anant.ui.task_link(t.name, t.subject)}<div class="anant-row-sub">${anant.esc(t.project || "")} · ${anant.esc(t.owner_name || "")}</div></div>
						<div class="anant-row-due is-late">${__("{0} days late", [t.days_late])}</div><div>${anant.ui.pill(t.anant_stage)}</div></div>`).join("")}</div>`)
						: anant.ui.empty(__("Nothing is late.")))}
				</div><div>
					${anant.ui.section(__("By project"), d.by_project.length ? `<div class="anant-table-wrap"><table class="table table-sm"><thead><tr><th>${__("Project")}</th>
						<th class="text-right">${__("Open")}</th><th class="text-right">${__("Done")}</th><th class="text-right">${__("Late")}</th></tr></thead><tbody>
						${d.by_project.map((p) => `<tr><td>${anant.esc(p.project)}</td><td class="text-right">${p.open}</td><td class="text-right">${p.done}</td>
						<td class="text-right ${p.overdue ? "text-danger" : ""}">${p.overdue}</td></tr>`).join("")}</tbody></table></div>` : anant.ui.empty(__("No projects yet.")))}
					${anant.ui.section(__("Review rounds per task"), d.review_rounds.length ? d.review_rounds.map((r) =>
						`<div class="anant-item-meta">${__("{0} round(s): {1} task(s)", [r.rounds, r.tasks])}</div>`).join("") : anant.ui.empty(__("No reviews yet.")))}
					${anant.ui.section(__("Check results"), `<div class="anant-item-meta">${check_cell("Quality")}</div><div class="anant-item-meta">${check_cell("Safety")}</div>`)}
				</div></div>`);
		});
	return render;
});
