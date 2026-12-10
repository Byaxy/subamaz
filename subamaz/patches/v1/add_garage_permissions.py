import frappe
from frappe.permissions import add_permission, update_permission_property

FULL = (
	"read", "write", "create", "delete", "submit", "cancel", "amend",
	"print", "email", "report", "export", "share", "import",
)
FULL_NONSUB = (
	"read", "write", "create", "delete", "print", "email", "report", "export", "share", "import",
)
RW = ("read", "write", "create", "submit", "print")
READ = ("read",)
NONE = ()

MATRIX = {
	"Project": {
		"Garage Manager": FULL_NONSUB,
		"Garage Service Advisor": ("read", "write", "create", "print"),
		"Garage Reception": ("read", "write", "create", "print"),
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": READ,
		"Garage Supervisor": ("read", "write", "print"),
	},
	"Quotation": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": READ,
		"Garage Supervisor": ("read", "write", "print"),
	},
	"Sales Order": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": READ,
		"Garage Supervisor": ("read", "write", "print"),
	},
	"Sales Invoice": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": FULL,
		"Garage Supervisor": READ,
	},
	"Payment Entry": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": FULL,
		"Garage Supervisor": READ,
	},
	"Purchase Invoice": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": FULL,
		"Garage Supervisor": READ,
	},
	"Receipt": {
		"Garage Manager": FULL,
		"Garage Service Advisor": RW,
		"Garage Reception": READ,
		"Garage Technician": NONE,
		"Garage Inspector": NONE,
		"Garage Accountant": FULL,
		"Garage Supervisor": READ,
	},
	"Expense": {
		"Garage Manager": FULL,
		"Garage Service Advisor": ("read", "write", "create", "print"),
		"Garage Reception": NONE,
		"Garage Technician": NONE,
		"Garage Inspector": NONE,
		"Garage Accountant": FULL,
		"Garage Supervisor": NONE,
	},
	"Garage Vehicle": {
		"Garage Manager": FULL_NONSUB,
		"Garage Service Advisor": ("read", "write", "create", "print"),
		"Garage Reception": ("read", "write", "create", "print"),
		"Garage Technician": READ,
		"Garage Inspector": READ,
		"Garage Accountant": READ,
		"Garage Supervisor": ("read", "write", "print"),
	},
	"Garage Settings": {
		"Garage Manager": ("read", "write", "print"),
		"Garage Service Advisor": READ,
		"Garage Reception": READ,
		"Garage Technician": NONE,
		"Garage Inspector": NONE,
		"Garage Accountant": READ,
		"Garage Supervisor": READ,
	},
}


def execute():
	for doctype, roles in MATRIX.items():
		for role, ptypes in roles.items():
			if ptypes:
				_grant(doctype, role, ptypes)
	_grant("Customer", "Garage Service Advisor", ("read", "write", "create"))
	_grant("Item", "Garage Service Advisor", READ)
	_grant("Warehouse", "Garage Service Advisor", READ)
	_grant("Quotation Lost Reason", "Garage Service Advisor", READ)
	for role in ("Garage Manager", "Garage Service Advisor", "Garage Supervisor"):
		_grant("Employee", role, READ)
		_grant("Account", role, READ)
		_grant("Cost Center", role, READ)
		_grant("Mode of Payment", role, READ)
		_grant("Supplier", role, READ)


def _grant(doctype, role, ptypes):
	exists = frappe.db.exists(
		"Custom DocPerm",
		{"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0},
	)
	if not exists:
		add_permission(doctype, role, 0, "read")
	for ptype in ptypes:
		update_permission_property(doctype, role, 0, ptype, 1)
