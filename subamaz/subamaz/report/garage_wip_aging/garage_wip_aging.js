// Copyright (c) 2026, SubaMaz Contributors
// See license.txt

frappe.query_reports["Garage WIP Aging"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			reqd: 1,
			default: frappe.defaults.get_user_default('Company'),
		},
		{
			fieldname: "stage",
			label: __("Stage"),
			fieldtype: "Select",
			options: "\nReceived\nCheck-up\nQuoted\nApproved\nIn Repair\nQuality Check\nReady\nDeclined",
		},
	],
};
