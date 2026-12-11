// Safety checks: home for safety officers. Safety adds how serious each failure is and Stop work.
anant.ui.register("anant-safety-inspections", __("Safety inspections"), (page) => anant.checks.screen(page, "Safety"), {
	needs: ["anant_inspections.bundle.js"],
});
