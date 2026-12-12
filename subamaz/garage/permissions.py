import frappe
from frappe import _

CHECKIN_ROLES = ("Garage Manager", "Garage Reception", "Garage Service Advisor")
QUOTE_ROLES = ("Garage Manager", "Garage Service Advisor")
BILLING_ROLES = ("Garage Manager", "Garage Service Advisor", "Garage Accountant")
START_ROLES = ("Garage Manager", "Garage Service Advisor", "Garage Supervisor")
WORK_ROLES = ("Garage Manager", "Garage Service Advisor", "Garage Technician")
QC_ROLES = (
	"Garage Manager",
	"Garage Service Advisor",
	"Garage Inspector",
	"Garage Supervisor",
)
BUY_ROLES = ("Garage Manager", "Garage Service Advisor", "Garage Accountant")
HANDOVER_ROLES = ("Garage Manager", "Garage Service Advisor")
INSPECTION_ROLES = (
	"Garage Manager",
	"Garage Service Advisor",
	"Garage Inspector",
	"Garage Supervisor",
)
MANAGER_ROLES = ("Garage Manager", "System Manager")


def has_any(roles):
	return bool(set(roles) & set(frappe.get_roles()))


def require(*roles):
	if has_any(roles):
		return
	frappe.throw(
		_("You need one of these roles: {0}.").format(", ".join(roles)),
		frappe.PermissionError,
	)


def employee_for_user(user=None):
	user = user or frappe.session.user
	return frappe.db.get_value("Employee", {"user_id": user}, "name")


def require_assigned_technician(doc):
	"""Technicians may only touch work they are assigned to."""
	roles = frappe.get_roles()
	if frappe.session.user == "Administrator" or "System Manager" in roles:
		return
	if "Garage Technician" not in roles:
		return
	employee = employee_for_user()
	if not employee or doc.get("technician") != employee:
		frappe.throw(
			_("You are not assigned as the technician for this job."),
			frappe.PermissionError,
		)
