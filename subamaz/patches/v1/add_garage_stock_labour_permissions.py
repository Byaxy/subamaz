import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.utils import nowdate

MATRIX = {
	"Task": {
		"Garage Technician": ("read",),
		"Garage Inspector": ("read",),
		"Garage Supervisor": ("read", "write"),
		"Garage Service Advisor": ("read", "write", "create"),
		"Garage Manager": ("read", "write", "create"),
	},
	"Timesheet": {
		"Garage Technician": ("read", "write", "create", "submit"),
		"Garage Supervisor": ("read", "write", "submit"),
		"Garage Inspector": ("read",),
		"Garage Service Advisor": ("read", "write", "create", "submit"),
		"Garage Manager": ("read", "write", "create", "submit", "delete", "cancel", "amend"),
	},
}


def execute():
	for doctype, roles in MATRIX.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		for role, ptypes in roles.items():
			if not frappe.db.exists("Role", role):
				continue
			_grant(doctype, role, ptypes)
	_ensure_activity_type()
	_seed_settings()


def _grant(doctype, role, ptypes):
	exists = frappe.db.exists(
		"Custom DocPerm",
		{"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0},
	)
	if not exists:
		add_permission(doctype, role, 0, "read")
	for ptype in ptypes:
		update_permission_property(doctype, role, 0, ptype, 1)


def _ensure_activity_type():
	if frappe.db.exists("Activity Type", "Garage Labour"):
		return
	frappe.get_doc(
		{"doctype": "Activity Type", "activity_type": "Garage Labour"}
	).insert(ignore_permissions=True)


def _seed_settings():
	values = {"activity_type": "Garage Labour", "tax_policy": "No Tax", "stock_cutover_date": nowdate()}
	for field, value in values.items():
		if frappe.db.get_single_value("Garage Settings", field) in (None, ""):
			frappe.db.set_single_value("Garage Settings", field, value)
