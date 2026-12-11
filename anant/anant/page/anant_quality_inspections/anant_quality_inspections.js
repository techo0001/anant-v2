// Quality checks: home for quality inspectors.
anant.ui.register("anant-quality-inspections", __("Quality inspections"), (page) => anant.checks.screen(page, "Quality"), {
	needs: ["anant_inspections.bundle.js"],
});
