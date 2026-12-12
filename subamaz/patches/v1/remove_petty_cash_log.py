import frappe

DOCTYPE = "Petty Cash Log"


def execute():
	"""H1: do not delete legacy records or DocTypes.

	The Petty Cash Log flow is unused, but historical rows are immutable under
	the hardening policy. Record what is still present and leave it untouched.
	"""
	if not frappe.db.exists("DocType", DOCTYPE):
		return
	count = frappe.db.count(DOCTYPE)
	frappe.logger("subamaz.migration").info(
		"Petty Cash Log preserved (not deleted): %s row(s)", count
	)
