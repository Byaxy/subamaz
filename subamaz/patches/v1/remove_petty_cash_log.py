import frappe

DOCTYPE = "Petty Cash Log"


def execute():
	"""Drop the unused Petty Cash Log doctype."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return
	frappe.db.delete(DOCTYPE)
	frappe.delete_doc("DocType", DOCTYPE, ignore_permissions=True, ignore_missing=True, force=True)
	frappe.clear_cache()
