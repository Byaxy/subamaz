# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe import _

SUPPORTED_DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice")


@frappe.whitelist()
def get_vehicle_context(doctype, name):
	"""Return the customer, current vehicle, and linked-document vehicle for a dialog."""
	doc = _get_document(doctype, name)
	linked_vehicle, conflicts = _linked_vehicles(doctype, doc)
	return {
		"customer": _customer_for(doc),
		"current_vehicle": doc.get("garage_vehicle"),
		"linked_vehicle": linked_vehicle,
		"prefill": linked_vehicle or doc.get("garage_vehicle"),
		"conflicts": conflicts,
	}


@frappe.whitelist(methods=["POST"])
def set_vehicle(doctype, name, vehicle):
	"""Set garage_vehicle on a submitted document after validating customer and links."""
	doc = _get_document(doctype, name)
	if doc.docstatus != 1:
		frappe.throw(_("Only submitted documents can be updated from this action."))
	customer = _customer_for(doc)
	if not customer:
		frappe.throw(_("This document is not linked to a customer."))
	if not vehicle:
		frappe.throw(_("Select a vehicle."))
	vehicle_customer = frappe.db.get_value("Garage Vehicle", vehicle, "customer")
	if not vehicle_customer:
		frappe.throw(_("Vehicle {0} not found.").format(vehicle))
	if vehicle_customer != customer:
		frappe.throw(_("Vehicle {0} does not belong to customer {1}.").format(vehicle, customer))

	linked_vehicle, conflicts = _linked_vehicles(doctype, doc)
	_validate_linked(vehicle, linked_vehicle, conflicts)

	previous = doc.get("garage_vehicle")
	frappe.db.set_value(doctype, name, "garage_vehicle", vehicle)
	_add_comment(doc, previous, vehicle)
	return {"vehicle": vehicle, "previous": previous, "linked_vehicle": linked_vehicle}


def _get_document(doctype, name):
	if doctype not in SUPPORTED_DOCTYPES:
		frappe.throw(_("Vehicle cannot be set on {0}.").format(doctype))
	if not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(doctype, name))
	doc = frappe.get_doc(doctype, name)
	if not frappe.has_permission(doctype, "write", doc):
		frappe.throw(
			_("Not permitted to update {0} {1}.").format(doctype, name), frappe.PermissionError
		)
	return doc


def _customer_for(doc):
	if doc.doctype == "Quotation":
		return doc.party_name if doc.quotation_to == "Customer" else None
	return doc.get("customer")


def _linked_vehicles(doctype, doc):
	"""Return the single linked vehicle, or conflicts when linked docs disagree."""
	rows = _linked_vehicle_rows(doctype, doc)
	vehicles = {row.vehicle for row in rows}
	if len(vehicles) > 1:
		return None, rows
	return (vehicles.pop() if vehicles else None), []


def _linked_vehicle_rows(doctype, doc):
	if doctype == "Quotation":
		return []
	if doctype == "Sales Order":
		names = {item.prevdoc_docname for item in doc.get("items") if item.prevdoc_docname}
		source_doctype = "Quotation"
	else:
		names = {item.sales_order for item in doc.get("items") if item.sales_order}
		source_doctype = "Sales Order"
	if not names:
		return []
	rows = frappe.get_all(
		source_doctype,
		filters={
			"name": ["in", list(names)],
			"docstatus": ["<", 2],
			"garage_vehicle": ["is", "set"],
		},
		fields=["name", "garage_vehicle"],
	)
	return [
		frappe._dict(doctype=source_doctype, name=row.name, vehicle=row.garage_vehicle) for row in rows
	]


def _validate_linked(vehicle, linked_vehicle, conflicts):
	if conflicts:
		details = ", ".join(f"{row.doctype} {row.name}: {row.vehicle}" for row in conflicts)
		frappe.throw(
			_("Linked documents carry different vehicles: {0}. Resolve the conflict first.").format(
				details
			)
		)
	if linked_vehicle and vehicle != linked_vehicle:
		frappe.throw(
			_("Vehicle must match {0} set on the linked document.").format(
				frappe.bold(linked_vehicle)
			)
		)


def _add_comment(doc, previous, vehicle):
	if previous == vehicle:
		return
	if previous:
		text = _("Vehicle changed from {0} to {1}.").format(previous, vehicle)
	else:
		text = _("Vehicle set to {0}.").format(vehicle)
	doc.add_comment("Comment", text=text)
