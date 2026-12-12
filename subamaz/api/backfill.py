import frappe
from frappe import _
from frappe.utils import flt, getdate

from subamaz.garage.project import make_project_name
from subamaz.garage.summary import refresh_project

LINKABLE = (
	"Quotation",
	"Sales Order",
	"Sales Invoice",
	"Delivery Note",
	"Payment Entry",
	"Purchase Invoice",
	"Purchase Order",
	"Stock Entry",
)
ITEM_TABLE = {
	"Sales Order": "Sales Order Item",
	"Sales Invoice": "Sales Invoice Item",
	"Delivery Note": "Delivery Note Item",
	"Purchase Invoice": "Purchase Invoice Item",
	"Purchase Order": "Purchase Order Item",
	"Stock Entry": "Stock Entry Detail",
}
STAGES = ("Approved", "In Repair", "Quality Check", "Ready")


@frappe.whitelist(methods=["GET"])
def preview(filters: dict | str | None = None):
	_require_manager()
	return build_preview(_parse(filters))


@frappe.whitelist(methods=["POST"])
def commit(proposal: dict | str | None = None, override_reason: str | None = None):
	_require_manager()
	proposal = _parse(proposal) or build_preview({})
	results = []
	for group in proposal.get("groups") or []:
		results.append(_commit_group(group, override_reason))
	return {
		"projects": [row["project"] for row in results],
		"created": sum(1 for row in results if row["created"]),
		"linked": sum(row["linked"] for row in results),
	}


@frappe.whitelist(methods=["POST"])
def assign_documents(
	doctype: str,
	name: str,
	project: str | None = None,
	override_reason: str | None = None,
	still_in_garage: int = 0,
	stage: str | None = None,
):
	_require_manager()
	_require_linkable(doctype)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if doc.docstatus != 1:
		frappe.throw(_("Only submitted documents can be linked to a job."))
	vehicle = _vehicle_for_document(doc)
	if not vehicle:
		frappe.throw(_("Could not find a garage vehicle for this document."))
	if project:
		_link_document(project, doctype, name, vehicle, override_reason)
		refresh_project(project)
		return {"project": project, "created": False}
	group = _document_group(doctype, name, doc, vehicle, still_in_garage, stage)
	return _commit_group(group, override_reason)


@frappe.whitelist(methods=["GET"])
def sync_vehicle_history(garage_vehicle: str):
	_require_manager()
	return build_preview({"garage_vehicle": garage_vehicle})


def build_preview(filters):
	vehicle_filter = filters.get("garage_vehicle") or filters.get("vehicle")
	customer_filter = filters.get("customer")
	groups, skipped = [], []
	grouped_invoices, grouped_quotations = set(), set()

	for order in _orders(vehicle_filter, customer_filter):
		group = _sales_order_group(order, customer_filter, vehicle_filter)
		if not group:
			skipped.append({"doctype": "Sales Order", "name": order.name, "reason": "no vehicle"})
			continue
		groups.append(group)
		grouped_invoices.update(group["invoice_names"])
		grouped_quotations.update(
			doc["name"] for doc in group["documents"] if doc["doctype"] == "Quotation"
		)

	for invoice in _direct_invoices(grouped_invoices, vehicle_filter, customer_filter):
		group = _direct_invoice_group(invoice, customer_filter)
		if not group:
			skipped.append({"doctype": "Sales Invoice", "name": invoice.name, "reason": "no vehicle"})
			continue
		groups.append(group)

	for quotation in _orphan_quotations(grouped_quotations, vehicle_filter, customer_filter):
		skipped.append(
			{"doctype": "Quotation", "name": quotation.name, "reason": "quotation only; assign manually"}
		)

	return _filter_permitted(
		{
			"groups": groups,
			"skipped": skipped,
			"totals": {
				"groups": len(groups),
				"documents": sum(len(group["documents"]) for group in groups),
				"skipped": len(skipped),
				"amount": sum(flt(group["amount"]) for group in groups),
			},
		},
		filters,
	)


def _filter_permitted(result, filters):
	"""Drop anything the caller may not read and enforce an optional Company scope."""
	company = filters.get("company")
	groups = []
	for group in result["groups"]:
		if company and group.get("company") != company:
			continue
		if not _can_read("Garage Vehicle", group.get("vehicle")):
			continue
		documents = [
			doc
			for doc in group["documents"]
			if _can_read(doc["doctype"], doc["name"])
		]
		if not documents:
			continue
		group["documents"] = documents
		groups.append(group)
	result["groups"] = groups
	result["skipped"] = [
		row for row in result["skipped"] if _can_read(row["doctype"], row["name"])
	]
	result["totals"] = {
		"groups": len(groups),
		"documents": sum(len(group["documents"]) for group in groups),
		"skipped": len(result["skipped"]),
		"amount": sum(flt(group["amount"]) for group in groups),
	}
	return result


def _can_read(doctype, name):
	return bool(name) and frappe.has_permission(doctype, "read", doc=name)


def _orders(vehicle_filter, customer_filter):
	filters = {"docstatus": 1, "project": ["in", ["", None]]}
	if customer_filter:
		filters["customer"] = customer_filter
	if vehicle_filter:
		filters["garage_vehicle"] = vehicle_filter
	return frappe.get_all(
		"Sales Order",
		filters=filters,
		fields=["name", "customer", "garage_vehicle", "company", "transaction_date"],
		order_by="transaction_date asc",
	)


def _sales_order_group(order, customer_filter, vehicle_filter):
	vehicle = _resolve_vehicle(order.customer, order.garage_vehicle, infer=True)
	if not vehicle:
		return None
	invoices = _invoices_for_order(order.name, customer_filter, vehicle_filter)
	payments = _payments_for_invoices(invoices)
	delivery_notes = _delivery_notes_for_order(order.name)
	quotations = _quotations_for_order(order.name)
	documents = _documents(
		[("Sales Order", order.name, order.transaction_date)],
		[("Sales Invoice", name) for name in invoices],
		[("Payment Entry", name) for name in payments],
		[("Delivery Note", name) for name in delivery_notes],
		[("Quotation", name) for name in quotations],
	)
	return {
		"key": f"Sales Order:{order.name}",
		"source_doctype": "Sales Order",
		"source_name": order.name,
		"customer": order.customer,
		"vehicle": vehicle,
		"company": order.company,
		"amount": _invoice_amount(invoices),
		"received_on": min(row[2] for row in documents if row[2]),
		"delivered_on": max(
			(row[2] for row in documents if row[2]), default=None
		),
		"invoice_names": invoices,
		"documents": [{"doctype": row[0], "name": row[1], "date": row[2]} for row in documents],
		"still_in_garage": False,
		"stage": "Delivered",
	}


def _direct_invoice_group(invoice, customer_filter):
	vehicle = _resolve_vehicle(invoice.customer, invoice.garage_vehicle, infer=False)
	if not vehicle:
		return None
	payments = _payments_for_invoices([invoice.name], customer_filter)
	documents = _documents(
		[("Sales Invoice", invoice.name, invoice.posting_date)],
		[],
		[("Payment Entry", name) for name in payments],
		[],
		[],
	)
	return {
		"key": f"Sales Invoice:{invoice.name}",
		"source_doctype": "Sales Invoice",
		"source_name": invoice.name,
		"customer": invoice.customer,
		"vehicle": vehicle,
		"company": invoice.company,
		"amount": flt(invoice.grand_total),
		"received_on": invoice.posting_date,
		"delivered_on": invoice.posting_date,
		"invoice_names": [invoice.name],
		"documents": [{"doctype": row[0], "name": row[1], "date": row[2]} for row in documents],
		"still_in_garage": False,
		"stage": "Delivered",
	}


def _commit_group(group, override_reason):
	key = group["key"]
	_validate_group(group)
	existing = frappe.db.get_value("Project", {"backfill_note": f"Backfilled: {key}"})
	created = False
	if existing:
		project = existing
	else:
		project = _create_project(group, key)
		created = True
	for doc in group["documents"]:
		_link_document(project, doc["doctype"], doc["name"], group["vehicle"], override_reason)
	refresh_project(project)
	return {"project": project, "created": created, "linked": len(group["documents"])}


def _create_project(group, key):
	settings = frappe.get_single("Garage Settings")
	project = frappe.new_doc("Project")
	project.project_name = make_project_name(
		group["vehicle"], group["customer"], group.get("received_on")
	)
	project.project_type = settings.project_type or "Vehicle Repair"
	project.company = group.get("company") or settings.company
	project.customer = group["customer"]
	project.garage_vehicle = group["vehicle"]
	project.received_on = group.get("received_on")
	project.is_backfilled = 1
	project.backfill_note = f"Backfilled: {key}"
	project.percent_complete_method = "Manual"
	if group.get("still_in_garage"):
		project.garage_stage = group.get("stage") if group.get("stage") in STAGES else "Approved"
		project.status = "Open"
		project.job_closed = 0
	else:
		project.garage_stage = "Delivered"
		project.status = "Completed"
		project.percent_complete = 100
		project.delivered_on = group.get("delivered_on")
		project.job_closed = 1
	project.insert()
	return project.name


def _validate_group(group):
	company = group.get("company")
	if company and not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} not found.").format(frappe.bold(company)))
	vehicle = group.get("vehicle")
	if vehicle and not _can_read("Garage Vehicle", vehicle):
		frappe.throw(
			_("You cannot verify garage vehicle {0}.").format(frappe.bold(vehicle)),
			frappe.PermissionError,
		)
	for doc in group.get("documents") or []:
		_require_linkable(doc["doctype"])
		if not frappe.db.exists(doc["doctype"], doc["name"]):
			frappe.throw(
				_("{0} {1} not found.").format(doc["doctype"], frappe.bold(doc["name"]))
			)
		if not frappe.has_permission(doc["doctype"], "write", doc=doc["name"]):
			frappe.throw(
				_("You cannot edit {0} {1}.").format(doc["doctype"], frappe.bold(doc["name"])),
				frappe.PermissionError,
			)


def _link_document(project, doctype, name, vehicle, override_reason=None):
	_require_linkable(doctype)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	project_customer, project_vehicle = frappe.db.get_value(
		"Project", project, ["customer", "garage_vehicle"]
	)
	customer = _document_customer(doc)
	if project_customer and customer and project_customer != customer:
		frappe.throw(
			_("{0} {1} belongs to another customer.").format(doctype, name)
		)
	if project_vehicle and vehicle and project_vehicle != vehicle:
		frappe.throw(
			_("{0} {1} belongs to another vehicle.").format(doctype, name)
		)
	current = doc.get("project")
	if current and current != project:
		if not override_reason:
			frappe.throw(
				_("{0} {1} is already on job {2}.").format(doctype, name, frappe.bold(current))
			)
		doc.add_comment(
			"Comment",
			text=_("Reassigned to {0} from {1}: {2}").format(project, current, override_reason),
		)
	updates = {"project": project}
	meta = frappe.get_meta(doctype)
	if meta.has_field("garage_vehicle") and not doc.get("garage_vehicle"):
		updates["garage_vehicle"] = vehicle
	billing = _billing_type(doc)
	if meta.has_field("garage_billing_type") and not doc.get("garage_billing_type"):
		updates["garage_billing_type"] = billing
	if doctype == "Sales Invoice" and meta.has_field("is_checkup_fee"):
		updates["is_checkup_fee"] = 1 if billing == "Check-up Fee" else 0
	frappe.db.set_value(doctype, name, updates, update_modified=False)
	_tag_items(doctype, name, project)
	if not current or current == project:
		doc.add_comment(
			"Comment",
			text=_("Linked to Garage Job {0} by {1} (backfill)").format(
				project, frappe.session.user
			),
		)


def _tag_items(doctype, name, project):
	child = ITEM_TABLE.get(doctype)
	if not child:
		return
	frappe.db.sql(
		f"UPDATE `tab{child}` SET project=%s WHERE parent=%s AND (project IS NULL OR project='')",
		(project, name),
	)


def _document_group(doctype, name, doc, vehicle, still_in_garage, stage):
	date = doc.get("transaction_date") or doc.get("posting_date")
	return {
		"key": f"{doctype}:{name}",
		"source_doctype": doctype,
		"source_name": name,
		"customer": doc.get("customer") or doc.get("party_name"),
		"vehicle": vehicle,
		"company": doc.company,
		"amount": flt(doc.get("grand_total")),
		"received_on": date,
		"delivered_on": date,
		"invoice_names": [name] if doctype == "Sales Invoice" else [],
		"documents": [{"doctype": doctype, "name": name, "date": date}],
		"still_in_garage": bool(still_in_garage),
		"stage": stage or "Delivered",
	}


def _invoices_for_order(order, customer_filter, vehicle_filter):
	parents = frappe.get_all(
		"Sales Invoice Item",
		filters={"docstatus": 1, "sales_order": order},
		pluck="parent",
		distinct=True,
	)
	if not parents:
		return []
	filters = {"name": ["in", parents], "docstatus": 1, "project": ["in", ["", None]]}
	if customer_filter:
		filters["customer"] = customer_filter
	if vehicle_filter:
		filters["garage_vehicle"] = vehicle_filter
	return frappe.get_all("Sales Invoice", filters=filters, pluck="name")


def _payments_for_invoices(invoices, customer_filter=None):
	if not invoices:
		return []
	filters = {
		"parenttype": "Payment Entry",
		"reference_doctype": "Sales Invoice",
		"reference_name": ["in", invoices],
	}
	parents = frappe.get_all(
		"Payment Entry Reference", filters=filters, pluck="parent", distinct=True
	)
	if not parents:
		return []
	pe_filters = {"name": ["in", parents], "docstatus": 1, "payment_type": "Receive"}
	if customer_filter:
		pe_filters["party"] = customer_filter
	return frappe.get_all("Payment Entry", filters=pe_filters, pluck="name")


def _delivery_notes_for_order(order):
	return frappe.get_all(
		"Delivery Note Item",
		filters={"docstatus": 1, "against_sales_order": order},
		pluck="parent",
		distinct=True,
	)


def _quotations_for_order(order):
	return frappe.get_all(
		"Sales Order Item",
		filters={"parent": order, "prevdoc_docname": ["!=", ""]},
		pluck="prevdoc_docname",
		distinct=True,
	)


def _direct_invoices(grouped_invoices, vehicle_filter, customer_filter):
	filters = {"docstatus": 1, "project": ["in", ["", None]]}
	if customer_filter:
		filters["customer"] = customer_filter
	if vehicle_filter:
		filters["garage_vehicle"] = vehicle_filter
	rows = frappe.get_all(
		"Sales Invoice",
		filters=filters,
		fields=["name", "customer", "garage_vehicle", "company", "posting_date", "grand_total"],
	)
	return [row for row in rows if row.name not in grouped_invoices]


def _orphan_quotations(grouped_quotations, vehicle_filter, customer_filter):
	filters = {"docstatus": 1, "project": ["in", ["", None]]}
	if customer_filter:
		filters["party_name"] = customer_filter
	if vehicle_filter:
		filters["garage_vehicle"] = vehicle_filter
	rows = frappe.get_all("Quotation", filters=filters, fields=["name"], limit_page_length=0)
	return [row for row in rows if row.name not in grouped_quotations]


def _documents(primary, invoices, payments, delivery_notes, quotations):
	rows = list(primary)
	for doctype, names in (
		("Sales Invoice", [r[1] for r in invoices]),
		("Payment Entry", [r[1] for r in payments]),
		("Delivery Note", [r[1] for r in delivery_notes]),
		("Quotation", [r[1] for r in quotations]),
	):
		for name in names:
			rows.append((doctype, name, _doc_date(doctype, name)))
	return rows


def _doc_date(doctype, name):
	field = "transaction_date" if doctype in ("Sales Order", "Quotation") else "posting_date"
	return frappe.db.get_value(doctype, name, field)


def _invoice_amount(invoices):
	if not invoices:
		return 0
	total = frappe.db.sql(
		"select coalesce(sum(grand_total),0) from `tabSales Invoice` where name in %s",
		(tuple(invoices),),
	)
	return flt(total[0][0])


def _resolve_vehicle(customer, vehicle, infer):
	if vehicle:
		return vehicle
	if not infer or not customer:
		return None
	vehicles = frappe.get_all("Garage Vehicle", filters={"customer": customer}, pluck="name")
	return vehicles[0] if len(vehicles) == 1 else None


def _vehicle_for_document(doc):
	vehicle = doc.get("garage_vehicle")
	if vehicle:
		return vehicle
	return _resolve_vehicle(_document_customer(doc), None, infer=True)


def _document_customer(doc):
	if doc.get("customer"):
		return doc.customer
	if doc.get("party_type") == "Customer":
		return doc.get("party")
	return doc.get("party_name")


def _billing_type(doc):
	for item in doc.get("items") or []:
		if item.get("item_code") == "Check-up Fee":
			return "Check-up Fee"
	return "Repair"


def _parse(value):
	if not value:
		return {}
	return frappe.parse_json(value) if isinstance(value, str) else value


def _require_linkable(doctype):
	if doctype not in LINKABLE:
		frappe.throw(
			_("Documents of type {0} cannot be linked to a garage job.").format(
				frappe.bold(doctype)
			)
		)


def _require_manager():
	if not set(("Garage Manager", "System Manager")) & set(frappe.get_roles()):
		frappe.throw(_("Only a Garage Manager can backfill."), frappe.PermissionError)
