// Anant Task Delivery: a standard Script Report on Anant's figures (data from anant.api.home.reports).
frappe.query_reports["Anant Task Delivery"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project",
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				return company ? { filters: { company } } : {};
			} },
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
		{ fieldname: "show", label: __("Show"), fieldtype: "Select", default: "All tasks",
			options: ["All tasks", "Done", "Late", "Reviewed", "With inspections"].map((v) => ({ value: v, label: __(v) })) },
	],
};
