// Copyright (c) 2026, SubaMaz Contributors
// See license.txt

frappe.query_reports["Repeat Repairs & Warranty"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			reqd: 1,
			default: frappe.defaults.get_user_default('Company'),
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.year_start(),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
	],
};
