import frappe

from subamaz.patches.v1.add_garage_custom_fields import FIELDS, _ensure_custom_field


def execute():
	for spec in FIELDS["Quotation"]:
		_ensure_custom_field("Quotation", spec)
		frappe.db.set_value(
			"Custom Field",
			f"Quotation-{spec['fieldname']}",
			{
				"insert_after": spec.get("insert_after"),
				"label": spec.get("label", ""),
			},
			update_modified=False,
		)
	frappe.clear_cache(doctype="Quotation")
