import frappe
from frappe import _
from frappe.utils import add_days, flt, now_datetime, nowdate

from subamaz.garage.project import make_project_name, set_stage

CHECKIN_ROLES = ("Garage Manager", "Garage Reception", "Garage Service Advisor")
QUOTE_ROLES = ("Garage Manager", "Garage Service Advisor")
BILLING_ROLES = ("Garage Manager", "Garage Service Advisor", "Garage Accountant")
SUBMITTED_DOCS = (
	"Quotation",
	"Sales Order",
	"Sales Invoice",
	"Payment Entry",
	"Purchase Invoice",
	"Stock Entry",
	"Delivery Note",
)


@frappe.whitelist(methods=["POST"])
def check_in(
	garage_vehicle,
	odometer_in=None,
	fuel_level=None,
	customer_complaint=None,
	brought_by=None,
	brought_by_phone=None,
	items_left_in_car=None,
	visit_type="New Repair",
	rework_of=None,
):
	_require(*CHECKIN_ROLES)
	vehicle = _get("Garage Vehicle", garage_vehicle)
	open_jobs = frappe.get_all(
		"Project",
		filters={
			"garage_vehicle": vehicle.name,
			"status": ["in", ["Open", "On hold"]],
		},
		pluck="name",
	)
	if open_jobs:
		frappe.throw(
			_("Vehicle {0} already has an open job: {1}.").format(
				frappe.bold(vehicle.name), frappe.bold(open_jobs[0])
			)
		)
	_validate_odometer(vehicle, odometer_in)

	project = frappe.new_doc("Project")
	project.project_name = make_project_name(vehicle.name, vehicle.customer, now_datetime())
	project.garage_vehicle = vehicle.name
	project.customer = vehicle.customer
	project.garage_stage = "Received"
	project.received_on = now_datetime()
	project.visit_type = visit_type or "New Repair"
	project.rework_of = rework_of
	project.odometer_in = odometer_in
	project.fuel_level = fuel_level
	project.customer_complaint = customer_complaint
	project.brought_by = brought_by
	project.brought_by_phone = brought_by_phone
	project.items_left_in_car = items_left_in_car
	project.insert()
	return {"project": project.name}


@frappe.whitelist(methods=["POST"])
def start_checkup(project):
	_require(*CHECKIN_ROLES)
	doc = _get("Project", project, "write")
	if doc.garage_stage != "Received":
		frappe.throw(_("Check-up can only start on a Received job."))
	set_stage(doc, "Check-up")
	return {"project": doc.name, "stage": "Check-up"}


@frappe.whitelist(methods=["POST"])
def make_quotation(project, items, billing_type="Repair"):
	_require(*QUOTE_ROLES)
	doc = _get("Project", project, "write")
	items = _rows(items)
	if not items:
		frappe.throw(_("Add at least one item to the quotation."))
	if billing_type == "Extra Work":
		if doc.garage_stage not in ("Approved", "In Repair", "Quality Check", "Ready"):
			frappe.throw(_("Extra work can only be quoted on an approved job."))
	elif doc.garage_stage not in ("Received", "Check-up"):
		frappe.throw(_("A quotation can only be made before approval."))

	quotation = _build_quotation(doc, items, billing_type)
	quotation.insert()
	if billing_type != "Extra Work":
		set_stage(doc, "Quoted")
	return {"quotation": quotation.name}


@frappe.whitelist(methods=["POST"])
def send_quotation(quotation):
	_require(*QUOTE_ROLES)
	doc = _get("Quotation", quotation, "write")
	if not doc.get("project"):
		frappe.throw(_("This quotation is not linked to a garage job."))
	if not doc.items:
		frappe.throw(_("Add items before sending the quotation."))
	if doc.docstatus == 0:
		doc.submit()
	elif doc.docstatus != 1:
		frappe.throw(_("Only a draft or submitted quotation can be sent."))
	project = _get("Project", doc.project, "write")
	if project.garage_stage in ("Received", "Check-up"):
		set_stage(project, "Quoted")
	return {"quotation": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def approve(
	quotation,
	method=None,
	approved_by_name=None,
	approved_on=None,
	consent_attachment=None,
	notes=None,
):
	_require(*QUOTE_ROLES)
	doc = _get("Quotation", quotation, "write")
	if doc.docstatus != 1:
		frappe.throw(_("Submit the quotation before recording approval."))
	if not method or not approved_by_name:
		frappe.throw(_("Approval method and the approver's name are required."))
	project = _get("Project", doc.project, "write")
	extra = doc.garage_billing_type == "Extra Work"
	if not extra and project.garage_stage != "Quoted":
		frappe.throw(_("The job is not at the Quoted stage."))
	if frappe.db.exists("Sales Order Item", {"prevdoc_docname": doc.name, "docstatus": ["<", 2]}):
		frappe.throw(_("This quotation already has a Sales Order."))

	_record_consent(doc, method, approved_by_name, approved_on, consent_attachment, notes)
	sales_order = _make_sales_order(doc)
	if extra:
		if project.garage_stage == "Ready":
			set_stage(project, "In Repair")
			frappe.db.set_value("Project", project.name, "qc_result", "Pending", update_modified=False)
	else:
		set_stage(project, "Approved")
	return {"sales_order": sales_order.name}


@frappe.whitelist(methods=["POST"])
def decline(quotation, lost_reasons=None, detailed_reason=None):
	_require(*QUOTE_ROLES)
	doc = _get("Quotation", quotation, "write")
	if doc.docstatus == 0:
		doc.submit()
	if doc.docstatus != 1:
		frappe.throw(_("Only a submitted quotation can be declined."))
	reason_names = [
		reason.get("lost_reason") if isinstance(reason, dict) else reason
		for reason in _rows(lost_reasons)
	]
	if not reason_names:
		frappe.throw(_("Select at least one Lost Reason."))
	doc.declare_enquiry_lost([{"lost_reason": reason} for reason in reason_names], [], detailed_reason)
	project = _get("Project", doc.project, "write")
	if doc.garage_billing_type != "Extra Work" and project.garage_stage == "Quoted":
		set_stage(project, "Declined")
	return {"quotation": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def checkup_fee_invoice(project, rate=None):
	_require(*BILLING_ROLES)
	settings = frappe.get_single("Garage Settings")
	if not settings.enable_checkup_fee:
		frappe.throw(_("Check-up fees are disabled in Garage Settings."))
	doc = _get("Project", project, "write")
	if doc.garage_stage != "Declined":
		frappe.throw(_("A check-up fee invoice is raised only on a Declined job."))
	if doc.fee_waived:
		frappe.throw(_("The check-up fee was waived for this job."))
	item = settings.checkup_fee_item or "Check-up Fee"
	if not frappe.db.exists("Item", item):
		frappe.throw(_("Set the check-up fee item in Garage Settings."))
	if rate is None:
		rate = frappe.db.get_value("Item", item, "standard_rate") or 0
	invoice = _build_direct_invoice(doc, item, rate, "Check-up Fee", is_checkup_fee=1)
	invoice.insert()
	return {"sales_invoice": invoice.name}


@frappe.whitelist(methods=["POST"])
def receive_deposit(sales_order, amount, mode_of_payment=None, reference_no=None, reference_date=None):
	_require(*BILLING_ROLES)
	order = _get("Sales Order", sales_order)
	if order.docstatus != 1:
		frappe.throw(_("Submit the Sales Order before taking a deposit."))
	amount = flt(amount)
	if amount <= 0:
		frappe.throw(_("Deposit amount must be greater than zero."))
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	bank_account = _payment_account(mode_of_payment, order.company)
	payment = get_payment_entry(
		"Sales Order", order.name, party_amount=amount, bank_account=bank_account
	)
	payment.posting_date = nowdate()
	payment.reference_no = reference_no
	payment.reference_date = reference_date or nowdate()
	if mode_of_payment:
		payment.mode_of_payment = mode_of_payment
	payment.project = order.get("project")
	payment.insert()
	payment.submit()
	receipt = _make_receipt(payment)
	return {"payment_entry": payment.name, "receipt": receipt.name}


@frappe.whitelist(methods=["POST"])
def cancel_checkin(project):
	_require(*CHECKIN_ROLES)
	doc = _get("Project", project, "write")
	if doc.get("job_closed"):
		frappe.throw(_("A closed job cannot be cancelled."))
	linked = _submitted_links(doc.name)
	if linked:
		frappe.throw(
			_("This job has submitted documents ({0}); it cannot be cancelled.").format(
				", ".join(linked)
			)
		)
	set_stage(doc, "Cancelled")
	doc.status = "Cancelled"
	doc.save()
	return {"project": doc.name, "stage": "Cancelled"}


def _build_quotation(project, items, billing_type):
	quotation = frappe.new_doc("Quotation")
	quotation.quotation_to = "Customer"
	quotation.party_name = project.customer
	quotation.customer_name = frappe.db.get_value(
		"Customer", project.customer, "customer_name"
	)
	quotation.company = project.company
	quotation.transaction_date = nowdate()
	quotation.valid_till = add_days(nowdate(), 7)
	quotation.project = project.name
	quotation.garage_vehicle = project.garage_vehicle
	quotation.garage_billing_type = billing_type
	_set_currency(quotation, project.company)
	for row in items:
		quotation.append("items", _quotation_row(row))
	return quotation


def _quotation_row(row):
	item_code = row.get("item_code")
	if not item_code:
		frappe.throw(_("Every quotation row needs an item."))
	uom = frappe.db.get_value("Item", item_code, "stock_uom")
	return {
		"item_code": item_code,
		"item_name": frappe.db.get_value("Item", item_code, "item_name"),
		"description": row.get("description") or frappe.db.get_value("Item", item_code, "description"),
		"qty": flt(row.get("qty")) or 1,
		"rate": flt(row.get("rate")),
		"uom": uom,
		"stock_uom": uom,
		"conversion_factor": 1,
	}


def _make_sales_order(quotation):
	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	order = make_sales_order(quotation.name)
	order.skip_delivery_note = 1
	order.project = quotation.project
	order.garage_vehicle = quotation.garage_vehicle
	order.garage_billing_type = quotation.garage_billing_type
	order.taxes_and_charges = None
	order.set("taxes", [])
	order.insert()
	order.submit()
	return order


def _record_consent(quotation, method, approved_by_name, approved_on, attachment, notes):
	frappe.db.set_value(
		"Quotation",
		quotation.name,
		{
			"approval_method": method,
			"approved_by_name": approved_by_name,
			"approved_on": approved_on or now_datetime(),
			"consent_attachment": attachment,
			"approval_notes": notes,
		},
		update_modified=False,
	)


def _build_direct_invoice(project, item, rate, billing_type, is_checkup_fee=0):
	invoice = frappe.new_doc("Sales Invoice")
	invoice.company = project.company
	invoice.customer = project.customer
	invoice.posting_date = nowdate()
	invoice.project = project.name
	invoice.garage_vehicle = project.garage_vehicle
	invoice.garage_billing_type = billing_type
	invoice.is_checkup_fee = is_checkup_fee
	invoice.update_stock = 0
	_set_currency(invoice, project.company)
	invoice.append(
		"items",
		{
			"item_code": item,
			"qty": 1,
			"rate": flt(rate),
			"uom": frappe.db.get_value("Item", item, "stock_uom"),
			"conversion_factor": 1,
		},
	)
	return invoice


def _make_receipt(payment):
	from subamaz.subamaz.doctype.receipt.receipt import create_receipt_from_pe

	receipt = create_receipt_from_pe(payment.name)
	receipt.insert()
	receipt.submit()
	return receipt


def _payment_account(mode_of_payment, company):
	if not mode_of_payment:
		company_account = frappe.db.get_value("Company", company, "default_bank_account")
		if not company_account:
			frappe.throw(_("Select a Mode of Payment for the deposit."))
		return company_account
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

	account = get_bank_cash_account(mode_of_payment, company)
	if not account or not account.get("account"):
		frappe.throw(
			_("Mode of Payment {0} has no account for this company.").format(
				frappe.bold(mode_of_payment)
			)
		)
	return account["account"]


def _set_currency(doc, company):
	currency = frappe.db.get_value("Company", company, "default_currency")
	doc.currency = currency
	doc.conversion_rate = 1
	doc.price_list_currency = currency
	doc.plc_conversion_rate = 1


def _validate_odometer(vehicle, odometer_in):
	if odometer_in in (None, ""):
		return
	if flt(odometer_in) >= flt(vehicle.current_mileage):
		return
	if "Garage Manager" not in frappe.get_roles():
		frappe.throw(_("Odometer cannot be below the last recorded value."))


def _submitted_links(project):
	linked = []
	for doctype in SUBMITTED_DOCS:
		if not frappe.get_meta(doctype).has_field("project"):
			continue
		if frappe.db.exists(doctype, {"project": project, "docstatus": 1}):
			linked.append(doctype)
	return linked


def _rows(value):
	if not value:
		return []
	if isinstance(value, str):
		try:
			value = frappe.parse_json(value)
		except Exception:
			value = [part.strip() for part in value.split(",") if part.strip()]
	return list(value)


def _get(doctype, name, ptype="read"):
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(doctype, name))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission(ptype)
	return doc


def _require(*roles):
	if set(roles) & set(frappe.get_roles()):
		return
	frappe.throw(
		_("You need one of these roles: {0}.").format(", ".join(roles)),
		frappe.PermissionError,
	)
