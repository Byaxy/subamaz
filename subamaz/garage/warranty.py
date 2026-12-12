import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from subamaz.garage import permissions


def check_warranty(project_doc, override_reason=None):
	if project_doc.visit_type != "Warranty":
		return
	original = frappe.db.get_value(
		"Project",
		project_doc.rework_of,
		["warranty_until", "garage_vehicle"],
		as_dict=True,
	)
	if not original:
		frappe.throw(_("The originating job was not found."))
	if original.garage_vehicle != project_doc.garage_vehicle:
		frappe.throw(_("The originating job belongs to another vehicle."))
	if original.warranty_until and getdate(original.warranty_until) >= getdate(nowdate()):
		return
	if not permissions.has_any(permissions.MANAGER_ROLES):
		frappe.throw(
			_("This comeback is outside warranty. A Garage Manager must override it."),
			frappe.PermissionError,
		)
	if not override_reason:
		frappe.throw(_("Enter a reason for the out-of-warranty override."))


def create_claim(project_doc):
	if project_doc.visit_type != "Warranty":
		return None
	if project_doc.get("warranty_claim"):
		return project_doc.warranty_claim
	claim = frappe.get_doc(
		{
			"doctype": "Warranty Claim",
			"customer": project_doc.customer,
			"company": project_doc.company,
			"complaint_date": nowdate(),
			"complaint": project_doc.customer_complaint or _("Warranty comeback"),
			"garage_vehicle": project_doc.garage_vehicle,
			"garage_originating_project": project_doc.rework_of,
			"garage_warranty_project": project_doc.name,
			"status": "Open",
		}
	)
	claim.insert(ignore_permissions=True)
	frappe.db.set_value(
		"Project", project_doc.name, "warranty_claim", claim.name, update_modified=False
	)
	project_doc.warranty_claim = claim.name
	return claim.name


def apply_warranty_pricing(quotation):
	quotation.garage_billing_type = "Warranty"
	for item in quotation.items:
		list_rate = flt(item.price_list_rate) or flt(item.rate)
		item.price_list_rate = list_rate
		item.discount_percentage = 100
		item.discount_amount = list_rate * flt(item.qty)
		item.rate = 0
	return quotation


def close_claim(project_doc, resolution_details):
	claim = project_doc.get("warranty_claim")
	if not claim or not frappe.db.exists("Warranty Claim", claim):
		return
	doc = frappe.get_doc("Warranty Claim", claim)
	doc.status = "Closed"
	doc.resolution_date = nowdate()
	doc.resolution_details = resolution_details
	doc.resolved_by = frappe.session.user
	doc.save(ignore_permissions=True)
