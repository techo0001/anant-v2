// Quality checks: home for quality inspectors.
anant.ui.register("anant-quality-inspections", __("Quality Inspections"), (page) => anant.checks.screen(page, "Quality"), {
	needs: ["anant_inspections.bundle.js"],
});
