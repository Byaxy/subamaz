import frappe

TRANSACTIONS = [
	{
		"label": "Job Flow",
		"items": ["Project", "Quotation", "Sales Order", "Sales Invoice"],
	}
]


def get_data():
	return {
		"fieldname": "garage_vehicle",
		"transactions": TRANSACTIONS,
	}
