import frappe

GATED_DOCTYPES = ("Role Capability", "Capability")


def execute():
	for doctype in GATED_DOCTYPES:
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
	frappe.clear_cache()
