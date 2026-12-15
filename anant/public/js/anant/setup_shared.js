// Pieces for Anant Setup: how the flaw check and the problems of a workflow are shown.
frappe.provide("anant.setup");

// Advice from the flaw check: amber, never blocking.
anant.setup.show_flaws = ($el, flaws, fatal = []) => {
	const f = flaws || [];
	$el.html(
		(fatal || []).length ? anant.setup.problems_html(fatal) : ""
	).append(
		f.length
			? `<div class="anant-callout is-amber" role="status"><strong>${__("Advice (does not stop you using this workflow):")}</strong>
				<ul>${f.map((x) => `<li>${anant.esc(x)}</li>`).join("")}</ul></div>`
			: `<div class="text-muted small">${__("No flaws found.")}</div>`
	);
};
anant.setup.problems_html = (problems) => `<div class="anant-banner" role="status"><strong>${__("Fix these in the Workflow builder before using this workflow:")}</strong>
	<ul>${problems.map((p) => `<li>${anant.esc(p)}</li>`).join("")}</ul></div>`;
