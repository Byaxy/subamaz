import frappe

OLD_DOCTYPE = "Garage Branding Settings"
NEW_DOCTYPE = "Garage Settings"
FIELDS = (
	"garage_name",
	"tagline",
	"motto",
	"logo",
	"favicon",
	"address",
	"phone",
	"email",
	"website",
)


def execute():
	if frappe.db.exists("DocType", OLD_DOCTYPE):
		_copy_values()
		frappe.delete_doc(
			"DocType",
			OLD_DOCTYPE,
			ignore_permissions=True,
			ignore_missing=True,
			force=True,
		)
		frappe.db.delete("Singles", {"doctype": OLD_DOCTYPE})
	frappe.clear_cache()


def _copy_values():
	old = frappe.db.get_singles_dict(OLD_DOCTYPE) or {}
	for fieldname in FIELDS:
		value = old.get(fieldname)
		if value in (None, ""):
			continue
		if frappe.db.get_single_value(NEW_DOCTYPE, fieldname) in (None, ""):
			frappe.db.set_single_value(NEW_DOCTYPE, fieldname, value)
