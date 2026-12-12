import frappe
from frappe import _
from frappe.utils import add_days, flt, now_datetime, nowdate


def create_from_line(quotation, item, reason=None):
	existing = frappe.db.get_value(
		"Garage Deferred Repair",
		{
			"quotation": quotation.name,
			"quotation_item": item.name,
			"status": ["in", ["Open", "Booked"]],
		},
		"name",
	)
	follow_up = item.get("garage_deferred_until") or add_days(nowdate(), 30)
	if existing:
		frappe.db.set_value(
			"Garage Deferred Repair",
			existing,
			{"follow_up_date": follow_up},
			update_modified=False,
		)
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Garage Deferred Repair",
			"customer": quotation.party_name or quotation.customer,
			"garage_vehicle": quotation.garage_vehicle,
			"originating_project": quotation.project,
			"quotation": quotation.name,
			"quotation_item": item.name,
			"finding": item.description,
			"recommended_service": item.item_code,
			"estimated_value": flt(item.amount),
			"reason": reason or _("Deferred by customer"),
			"follow_up_date": follow_up,
			"status": "Open",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def convert(name, quotation_name):
	doc = frappe.get_doc("Garage Deferred Repair", name)
	if doc.status == "Converted":
		return doc.name
	doc.status = "Converted"
	doc.later_quotation = quotation_name
	doc.converted_on = now_datetime()
	doc.converted_by = frappe.session.user
	doc.save(ignore_permissions=True)
	return doc.name


def reopen_for_quotation(quotation_name):
	names = frappe.get_all(
		"Garage Deferred Repair",
		filters={"later_quotation": quotation_name, "status": "Converted"},
		pluck="name",
	)
	for name in names:
		doc = frappe.get_doc("Garage Deferred Repair", name)
		doc.status = "Open"
		doc.later_quotation = None
		doc.converted_on = None
		doc.converted_by = None
		doc.save(ignore_permissions=True)
	return len(names)


def due(limit=200):
	return frappe.get_all(
		"Garage Deferred Repair",
		filters={"status": "Open", "follow_up_date": ["<=", nowdate()]},
		fields=["name", "customer", "garage_vehicle", "follow_up_date", "last_contact_on"],
		limit_page_length=limit,
	)


def on_quotation_cancel(doc, method=None):
	reopen_for_quotation(doc.name)
