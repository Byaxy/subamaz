import frappe
from frappe.permissions import add_permission, update_permission_property

ROLES = (
	"Garage Manager",
	"Garage Service Advisor",
	"Garage Reception",
	"Garage Technician",
	"Garage Inspector",
	"Garage Supervisor",
	"Garage Accountant",
)


def execute():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			continue
		exists = frappe.db.exists(
			"Custom DocPerm",
			{"parent": "Project Type", "role": role, "permlevel": 0, "if_owner": 0},
		)
		if not exists:
			add_permission("Project Type", role, 0, "read")
		update_permission_property("Project Type", role, 0, "read", 1)
