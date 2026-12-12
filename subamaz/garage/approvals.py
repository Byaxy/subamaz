import frappe
from frappe import _
from frappe.utils import flt

from subamaz.garage import deferred

APPROVED = "Approved"
PENDING = "Pending"
DECLINED = "Declined"
DEFERRED = "Deferred"
STATUSES = (APPROVED, PENDING, DECLINED, DEFERRED)


def approve_all(quotation):
	for item in quotation.items:
		if item.get("garage_approval_status") in (DECLINED, DEFERRED):
			continue
		item.garage_approval_status = APPROVED
		item.garage_approved_qty = flt(item.qty)
	quotation.save()


def record_line_decisions(quotation, decisions):
	doc = frappe.get_doc("Quotation", quotation)
	if doc.docstatus != 1:
		frappe.throw(_("Submit the quotation before recording line decisions."))
	rows = {row.name: row for row in doc.items}
	for decision in _rows(decisions):
		row = rows.get(decision.get("name"))
		if not row:
			continue
		status = decision.get("status")
		if status not in (APPROVED, DECLINED, DEFERRED):
			frappe.throw(_("Unknown line decision {0}.").format(status))
		row.garage_approval_status = status
		if status == APPROVED:
			row.garage_approved_qty = flt(decision.get("qty")) or flt(row.qty)
		if status == DEFERRED:
			row.garage_deferred_until = decision.get("deferred_until")
			deferred.create_from_line(doc, row, decision.get("reason"))
	doc.save()
	return {"quotation": doc.name}


def pending_lines(project):
	pending = []
	for name in frappe.get_all(
		"Quotation", filters={"project": project, "docstatus": 0}, pluck="name"
	):
		pending.append({"quotation": name, "item": None})
	quotations = frappe.get_all(
		"Quotation",
		filters={"project": project, "docstatus": 1, "status": ["not in", ["Ordered", "Lost"]]},
		pluck="name",
	)
	for name in quotations:
		for item in frappe.get_doc("Quotation", name).items:
			if item.get("garage_approval_status") == PENDING:
				pending.append({"quotation": name, "item": item.name})
	return pending


def approved_items(quotation):
	return [
		item
		for item in quotation.items
		if item.get("garage_approval_status") in (APPROVED, None, "")
	]


def make_sales_order_from_quotation(quotation):
	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	approved = {item.name: item for item in approved_items(quotation)}
	if not approved:
		frappe.throw(_("Approve at least one quotation line before creating a Sales Order."))
	order = make_sales_order(quotation.name)
	order.items = [
		item for item in order.items if item.get("quotation_item") in approved
	]
	if not order.items:
		frappe.throw(_("No approved quotation lines reached the Sales Order."))
	for item in order.items:
		source = approved[item.quotation_item]
		qty = flt(source.get("garage_approved_qty")) or flt(source.qty)
		item.qty = qty
	return order


def _rows(value):
	if not value:
		return []
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return list(value)
