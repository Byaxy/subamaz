import frappe
from frappe.permissions import add_permission, update_permission_property

# H1: garage finance/reporting roles must be able to open the Report doctype so
# the restricted report API can check Report read permission. Idempotent.
REPORT_ROLES = ("Garage Manager", "Garage Accountant")


def execute():
	if not frappe.db.exists("DocType", "Report"):
		return
	for role in REPORT_ROLES:
		if not frappe.db.exists("Role", role):
			continue
		exists = frappe.db.exists(
			"Custom DocPerm",
			{"parent": "Report", "role": role, "permlevel": 0, "if_owner": 0},
		)
		if not exists:
			add_permission("Report", role, 0, "read")
		update_permission_property("Report", role, 0, "read", 1)
