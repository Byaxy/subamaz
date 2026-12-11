import frappe


def execute():
	frappe.delete_doc(
		"Custom Field", "Project-customer_signature", ignore_missing=True, force=True
	)
	frappe.db.set_value(
		"Custom Field",
		"Project-garage_release_section",
		"insert_after",
		"warranty_until",
		update_modified=False,
	)
	frappe.clear_cache(doctype="Project")
