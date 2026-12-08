import frappe

TRANSACTIONS = [
	{
		"label": "Job Flow",
		"items": ["Project", "Quotation", "Sales Order", "Sales Invoice"],
	}
]


def get_data():
	# guard for phases not yet built: only surface doctypes that exist
	transactions = [
		{**group, "items": [dt for dt in group["items"] if frappe.db.exists("DocType", dt)]}
		for group in TRANSACTIONS
	]
	return {
		"fieldname": "garage_vehicle",
		"transactions": [group for group in transactions if group["items"]],
	}
