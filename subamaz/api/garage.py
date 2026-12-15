import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

from subamaz.garage import approvals as garage_approvals
from subamaz.garage import billing as garage_billing
from subamaz.garage import deferred as garage_deferred
from subamaz.garage import labour as garage_labour
from subamaz.garage import quoting as garage_quoting
from subamaz.garage import stock as garage_stock
from subamaz.garage import tasks as garage_tasks
from subamaz.garage import templates as garage_templates
from subamaz.garage import warranty as garage_warranty
from subamaz.garage.actions import get_job_actions as build_job_actions
from subamaz.garage.credits import handover_readiness, release_invoices
from subamaz.garage.permissions import (
	BILLING_ROLES,
	BUY_ROLES,
	CHECKIN_ROLES,
	HANDOVER_ROLES,
	INSPECTION_ROLES,
	QC_ROLES,
	QUOTE_ROLES,
	START_ROLES,
	WORK_ROLES,
	require_assigned_technician,
)
from subamaz.garage.project import make_project_name, set_stage, transition
from subamaz.garage.summary import refresh_project
from subamaz.garage.transitions import action, submitted_references

WORKING_STAGES = ("Approved", "In Repair", "Quality Check", "Ready")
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
	promise_date=None,
	warranty_override_reason=None,
):
	_require(*CHECKIN_ROLES)
	vehicle = frappe.get_doc("Garage Vehicle", garage_vehicle, for_update=True)
	vehicle.check_permission("read")
	open_jobs = frappe.get_all(
		"Project",
		filters={
			"garage_vehicle": vehicle.name,
			"status": ["in", ["Open", "On hold"]],
		},
		fields=["name", "odometer_in", "customer_complaint"],
	)
	if open_jobs:
		existing = open_jobs[0]
		if _same_checkin(existing, odometer_in, customer_complaint):
			return {"project": existing.name, "existing": True}
		frappe.throw(
			_("Vehicle {0} already has an open job: {1}.").format(
				frappe.bold(vehicle.name), frappe.bold(existing.name)
			)
		)
	_validate_odometer(vehicle, odometer_in)

	project = frappe.new_doc("Project")
	project.project_name = make_project_name(vehicle.name, vehicle.customer, now_datetime())
	project.garage_vehicle = vehicle.name
	project.customer = vehicle.customer
	project.garage_stage = "Received"
	project.received_on = now_datetime()
	project.stage_changed_on = project.received_on
	project.promise_date = promise_date
	project.visit_type = visit_type or "New Repair"
	project.rework_of = rework_of
	project.odometer_in = odometer_in
	project.fuel_level = fuel_level
	project.customer_complaint = customer_complaint
	project.brought_by = brought_by
	project.brought_by_phone = brought_by_phone
	project.items_left_in_car = items_left_in_car
	garage_warranty.check_warranty(project, warranty_override_reason)
	project.insert()
	garage_warranty.create_claim(project)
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

	existing = _existing_draft_quotation(doc, items, billing_type)
	if existing:
		return {"quotation": existing, "existing": True}
	open_draft = garage_quoting.open_draft(doc.name, billing_type)
	if open_draft:
		frappe.throw(
			_("Draft quotation {0} already exists for this job. Open it to edit.").format(
				frappe.bold(open_draft)
			)
		)

	if billing_type == "Extra Work":
		if doc.garage_stage not in ("Approved", "In Repair", "Quality Check", "Ready"):
			frappe.throw(_("Extra work can only be quoted on an approved job."))
	elif doc.garage_stage not in ("Received", "Check-up"):
		frappe.throw(_("A quotation can only be made before approval."))

	quotation = _build_quotation(doc, items, billing_type)
	quotation.insert()
	return {"quotation": quotation.name}


@frappe.whitelist()
def get_item_rate(item_code, project, qty=1):
	"""Return the selling price list rate for an item on a garage job."""
	project_doc = _get("Project", project)
	if not item_code:
		frappe.throw(_("Select an item first."))
	price_list = _selling_price_list(project_doc.customer)
	details = _item_details_for(project_doc, item_code, qty, price_list)
	return {
		"rate": flt(details.get("rate") or details.get("price_list_rate")),
		"price_list_rate": flt(details.get("price_list_rate")),
		"description": details.get("description"),
		"uom": details.get("uom"),
		"selling_price_list": price_list,
	}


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
	decisions=None,
):
	_require(*QUOTE_ROLES)
	doc = _get("Quotation", quotation, "write")
	if doc.docstatus != 1:
		frappe.throw(_("Submit the quotation before recording approval."))
	if not method or not approved_by_name:
		frappe.throw(_("Approval method and the approver's name are required."))
	project = _get("Project", doc.project, "write")
	extra = doc.garage_billing_type == "Extra Work"
	existing_order = frappe.db.get_value(
		"Sales Order Item", {"prevdoc_docname": doc.name, "docstatus": ["<", 2]}, "parent"
	)
	if existing_order:
		return {"sales_order": existing_order, "existing": True}
	if not extra and project.garage_stage != "Quoted":
		frappe.throw(_("The job is not at the Quoted stage."))

	_record_consent(doc, method, approved_by_name, approved_on, consent_attachment, notes)
	if decisions:
		garage_approvals.record_line_decisions(doc.name, decisions)
	else:
		garage_approvals.approve_all(doc)
	sales_order = _make_sales_order(doc)
	if extra:
		if project.garage_stage == "Ready":
			set_stage(project, "In Repair")
			frappe.db.set_value("Project", project.name, "qc_result", "Pending", update_modified=False)
	else:
		set_stage(project, "Approved")
	if extra or project.get("work_started_on"):
		project.reload()
		if _seed_work_items(project):
			project.save()
		garage_labour.ensure_tasks(project)
		garage_tasks.sync_tasks_team(project)
	return {"sales_order": sales_order.name}


@frappe.whitelist(methods=["POST"])
def decline(quotation, lost_reasons=None, detailed_reason=None):
	_require(*QUOTE_ROLES)
	doc = _get("Quotation", quotation, "write")
	if doc.docstatus == 0:
		_mark_lines_declined(doc)
		doc.submit()
	elif doc.docstatus == 1:
		_mark_lines_declined(doc)
		doc.save()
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
	existing = _existing_so_payment(order.name, amount)
	if existing:
		return {
			"payment_entry": existing,
			"receipt": frappe.db.get_value("Payment Entry", existing, "custom_receipt"),
			"existing": True,
		}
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
	transition(doc, "Cancelled", comment=_("Check-in cancelled"))
	return {"project": doc.name, "stage": "Cancelled"}


@frappe.whitelist(methods=["POST"])
def start_work(project, technician=None, technicians=None):
	_require(*START_ROLES)
	doc = _get("Project", project, "write")
	if garage_approvals.pending_lines(doc.name):
		frappe.throw(_("Approve or decline every quotation line before starting work."))
	if doc.garage_stage not in ("Approved", "In Repair"):
		frappe.throw(_("Work can only start on an approved job."))
	if not frappe.db.exists("Sales Order", {"project": doc.name, "docstatus": 1}):
		frappe.throw(_("Approve a Sales Order before starting work."))
	added = _seed_work_items(doc)
	team = _rows(technicians) if technicians else None
	if team:
		garage_tasks.set_project_team(doc, team, technician)
	elif technician:
		garage_tasks.set_project_team(
			doc, [{"employee": technician, "primary": 1}], technician
		)
	elif doc.technician and not doc.get("garage_technicians"):
		garage_tasks.set_project_team(
			doc, [{"employee": doc.technician, "primary": 1}], doc.technician
		)
	if not doc.work_started_on:
		doc.work_started_on = now_datetime()
	doc.save()
	if doc.garage_stage == "Approved":
		set_stage(doc, "In Repair")
	garage_labour.ensure_tasks(doc)
	garage_tasks.sync_tasks_team(doc)
	return {"project": doc.name, "work_items": len(doc.work_items), "added": added}


@frappe.whitelist(methods=["POST"])
def save_work_items(project, work_items):
	_require(*WORK_ROLES)
	doc = _get("Project", project)
	if doc.garage_stage not in ("In Repair", "Quality Check"):
		frappe.throw(_("Work items can only be edited while the job is in repair."))
	require_assigned_technician(doc)
	_apply_work_items(doc, work_items)
	_save_work_rows(doc)
	return {"project": doc.name, "work_items": len(doc.work_items)}


@frappe.whitelist(methods=["POST"])
def work_done(project, work_items=None):
	_require(*WORK_ROLES)
	doc = _get("Project", project)
	require_assigned_technician(doc)
	if doc.garage_stage != "In Repair":
		frappe.throw(_("Work can only be marked done while the job is in repair."))
	if work_items:
		_apply_work_items(doc, work_items)
		_save_work_rows(doc)
		doc.reload()
	if not doc.technician:
		frappe.throw(_("Assign a technician before marking work done."))
	garage_labour.ensure_tasks(doc)
	garage_tasks.complete_tasks_for_done_work_items(doc.name)
	has_tasks = bool(garage_tasks.project_tasks(doc.name))
	if has_tasks:
		incomplete = garage_tasks.incomplete_tasks(doc.name)
		if incomplete:
			frappe.throw(
				_("Complete every garage task before finishing: {0}.").format(
					", ".join(row.subject for row in incomplete)
				)
			)
	elif not doc.work_items or any(not row.done for row in doc.work_items):
		frappe.throw(_("Tick every work item as done before finishing."))
	_warn_qty_mismatch(doc)
	set_stage(doc, "Quality Check", ignore_permissions=True)
	return {"project": doc.name, "stage": "Quality Check"}


CHECKUP_SCALARS = (
	"test_drive_done",
	"inspection_done",
	"computer_diagnosis_done",
	"scan_report",
	"diagnosis_summary",
)


@frappe.whitelist(methods=["POST"])
def save_checkup(project, values):
	"""Narrow Inspector/Supervisor update of check-up fields and findings."""
	_require(*INSPECTION_ROLES)
	doc = _get("Project", project)
	if doc.job_closed:
		frappe.throw(_("This job is closed. Reopen it before editing the check-up."))
	data = frappe.parse_json(values) if isinstance(values, str) else (values or {})
	for field in CHECKUP_SCALARS:
		if field in data:
			doc.set(field, data[field])
	if "findings" in data:
		doc.set("findings", [])
		for row in data["findings"] or []:
			doc.append("findings", row)
	doc.save(ignore_permissions=True)
	return {"project": doc.name}


@frappe.whitelist()
def get_job_actions(project):
	"""Server-computed action manifest for a garage job."""
	doc = _get("Project", project)
	return build_job_actions(doc)


@frappe.whitelist(methods=["POST"])
def apply_service_template(project, template):
	_require(*QUOTE_ROLES)
	_get("Project", project)
	return garage_templates.apply_service_template(project, template)


@frappe.whitelist(methods=["POST"])
def apply_inspection_template(project, template):
	_require(*INSPECTION_ROLES)
	_get("Project", project)
	return garage_templates.apply_inspection_template(project, template)


@frappe.whitelist(methods=["POST"])
def add_findings_to_quotation(project, quotation, findings):
	_require(*QUOTE_ROLES)
	_get("Quotation", quotation, "write")
	return garage_templates.add_findings_to_quotation(project, quotation, findings)


@frappe.whitelist(methods=["POST"])
def record_line_decisions(quotation, decisions):
	_require(*QUOTE_ROLES)
	return garage_approvals.record_line_decisions(quotation, decisions)


@frappe.whitelist(methods=["POST"])
def run_reminders():
	_require("Garage Manager", "System Manager")
	from subamaz.garage import reminders

	reminders.run_daily()
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def convert_deferred(deferred, quotation):
	_require(*QUOTE_ROLES)
	return {"deferred": garage_deferred.convert(deferred, quotation)}


@frappe.whitelist(methods=["POST"])
def new_draft_quotation(project, billing_type="Repair"):
	"""Create a prefilled native draft Quotation and let the user edit it."""
	_require(*QUOTE_ROLES)
	doc = _get("Project", project, "write")
	if billing_type == "Extra Work":
		if doc.garage_stage not in WORKING_STAGES:
			frappe.throw(_("Extra work can only be quoted on an approved job."))
	elif doc.garage_stage not in ("Received", "Check-up"):
		frappe.throw(_("A quotation can only be made before approval."))
	existing = garage_quoting.open_draft(doc.name, billing_type)
	if existing:
		return {"quotation": existing, "existing": True}
	quotation = _build_quotation(doc, [], billing_type)
	quotation.flags.ignore_mandatory = True
	quotation.insert()
	return {"quotation": quotation.name}


@frappe.whitelist()
def get_workshop_rows(project):
	"""Server data for the Technician workshop dialog."""
	doc = _get("Project", project)
	rows = [
		{
			"name": row.name,
			"qty": row.qty,
			"description": row.description,
			"kind": row.kind,
			"item": row.item,
			"task": row.task,
			"done": row.done,
			"issued_qty": row.get("issued_qty") or 0,
			"returned_qty": row.get("returned_qty") or 0,
		}
		for row in doc.get("work_items") or []
	]
	tasks = frappe.get_all(
		"Task",
		filters={"project": doc.name},
		fields=["name", "subject", "status"],
	)
	return {
		"project": doc.name,
		"stage": doc.garage_stage,
		"job_closed": doc.job_closed,
		"editable": doc.garage_stage in ("In Repair", "Quality Check") and not doc.job_closed,
		"work_items": rows,
		"tasks": tasks,
	}


@frappe.whitelist(methods=["POST"])
def qc_pass(project):
	_require(*QC_ROLES)
	doc = _get("Project", project, "write")
	if doc.garage_stage != "Quality Check":
		frappe.throw(_("Quality check can only pass from the Quality Check stage."))
	doc.qc_result = "Passed"
	doc.qc_by = frappe.session.user
	doc.qc_on = now_datetime()
	set_stage(doc, "Ready")
	return {"project": doc.name, "stage": "Ready"}


@frappe.whitelist(methods=["POST"])
def qc_fail(project, qc_notes):
	_require(*QC_ROLES)
	if not qc_notes:
		frappe.throw(_("Add a note explaining the quality check failure."))
	doc = _get("Project", project, "write")
	if doc.garage_stage != "Quality Check":
		frappe.throw(_("Quality check can only fail from the Quality Check stage."))
	doc.qc_result = "Failed"
	doc.qc_by = frappe.session.user
	doc.qc_on = now_datetime()
	doc.qc_notes = qc_notes
	set_stage(doc, "In Repair")
	garage_tasks.reopen_completed_tasks(
		doc.name, _("QC failed: {0}").format(qc_notes)
	)
	return {"project": doc.name, "stage": "In Repair"}


@frappe.whitelist(methods=["POST"])
def add_task(
	project,
	subject,
	description=None,
	technicians=None,
	planned_hours=None,
	qc_required=0,
):
	_require(
		"Garage Manager",
		"Garage Service Advisor",
		"Garage Supervisor",
		"System Manager",
	)
	_get("Project", project)
	name = garage_tasks.add_manual_task(
		project,
		subject,
		description=description,
		technicians=_rows(technicians) if technicians else None,
		planned_hours=planned_hours,
		qc_required=qc_required,
	)
	return {"task": name}


@frappe.whitelist()
def get_project_tasks(project):
	_get("Project", project)
	return garage_tasks.project_tasks(project)


@frappe.whitelist(methods=["POST"])
def buy_part(
	project,
	supplier,
	item_code,
	qty=1,
	rate=0,
	update_stock=0,
	is_paid=0,
	warehouse=None,
	mode_of_payment=None,
):
	_require(*BUY_ROLES)
	doc = _get("Project", project)
	if doc.garage_stage not in WORKING_STAGES:
		frappe.throw(_("Parts can only be bought for an approved job."))
	_validate_supplier(supplier, doc.company)
	if not frappe.db.exists("Item", item_code):
		frappe.throw(_("Item {0} not found.").format(item_code))
	is_stock = cint(frappe.db.get_value("Item", item_code, "is_stock_item"))
	if cint(update_stock) and not is_stock:
		frappe.throw(_("Only stock items can be received into stock."))
	warehouse = warehouse or frappe.db.get_single_value("Garage Settings", "parts_warehouse")

	pi = frappe.new_doc("Purchase Invoice")
	pi.company = doc.company
	pi.supplier = supplier
	pi.posting_date = nowdate()
	pi.project = doc.name
	_set_currency(pi, doc.company)
	pi.update_stock = cint(update_stock)
	row = {
		"item_code": item_code,
		"qty": flt(qty),
		"rate": flt(rate),
		"project": doc.name,
		"cost_center": frappe.db.get_single_value("Garage Settings", "cost_center"),
	}
	if cint(update_stock):
		row["warehouse"] = warehouse
	else:
		row["expense_account"] = _expense_account(doc.company)
	pi.append("items", row)
	if cint(is_paid):
		pi.is_paid = 1
		if mode_of_payment:
			pi.mode_of_payment = mode_of_payment
			if not pi.cash_bank_account:
				pi.cash_bank_account = _payment_account(mode_of_payment, doc.company)
		pi.run_method("calculate_taxes_and_totals")
		pi.paid_amount = flt(pi.grand_total)
	pi.insert()
	return {"purchase_invoice": pi.name}


@frappe.whitelist()
def get_part_rows(project, mode="issue"):
	_require(*sorted(set(WORK_ROLES + START_ROLES)))
	_get("Project", project)
	return garage_stock.part_rows(project, mode)


@frappe.whitelist()
def get_return_rows(source_stock_entry):
	_require(*sorted(set(WORK_ROLES + START_ROLES)))
	_get("Stock Entry", source_stock_entry)
	return garage_stock.return_rows(source_stock_entry)


@frappe.whitelist(methods=["POST"])
def request_parts(project, rows, request_type="Material Issue"):
	_require(*WORK_ROLES)
	doc = _get("Project", project)
	name = garage_stock.request_parts(doc.name, rows, request_type)
	return {"material_request": name}


@frappe.whitelist(methods=["POST"])
def issue_parts(project, rows, posting_datetime=None):
	_require(*START_ROLES)
	doc = _get("Project", project)
	name = garage_stock.issue_parts(doc.name, rows, posting_datetime)
	return {"stock_entry": name}


@frappe.whitelist(methods=["POST"])
def return_parts(source_stock_entry, rows, posting_datetime=None):
	_require(*START_ROLES)
	name = garage_stock.return_parts(source_stock_entry, rows, posting_datetime)
	return {"stock_entry": name}


@frappe.whitelist(methods=["POST"])
def submit_stock_entry(name):
	return garage_stock.submit_stock_entry(name)


@frappe.whitelist(methods=["POST"])
def log_time(
	project,
	task,
	employee=None,
	activity_type=None,
	hours=None,
	from_time=None,
	to_time=None,
	notes=None,
):
	_require(*WORK_ROLES)
	name = garage_labour.log_time(
		project,
		task,
		employee=employee,
		activity_type=activity_type,
		hours=hours,
		from_time=from_time,
		to_time=to_time,
		notes=notes,
	)
	return {"timesheet": name}


@frappe.whitelist(methods=["POST"])
def submit_timesheet(name):
	return garage_labour.submit_timesheet(name)


@frappe.whitelist(methods=["POST"])
def extra_quotation(project, items):
	_require(*QUOTE_ROLES)
	return make_quotation(project, items, billing_type="Extra Work")


@frappe.whitelist(methods=["POST"])
def stop_job(project, reason):
	_require("Garage Manager")
	if not reason:
		frappe.throw(_("A reason is required to stop a job."))
	doc = _get("Project", project, "write")
	if doc.garage_stage not in ("Approved", "In Repair"):
		frappe.throw(_("Only an approved or in-repair job can be stopped."))
	doc.job_outcome = "Stopped"
	transition(doc, "Ready", comment=_("Job stopped: {0}").format(reason))
	return {"project": doc.name, "stage": "Ready"}


@frappe.whitelist(methods=["POST"])
def make_invoice(project):
	_require(*BILLING_ROLES)
	doc = _get("Project", project, "write")
	existing = frappe.db.get_value("Sales Invoice", {"project": doc.name, "docstatus": 0}, "name")
	if existing:
		return {"sales_invoice": existing, "existing": True}
	_validate_invoice_gate(doc)
	orders = _unbilled_orders(doc.name)
	if not orders:
		frappe.throw(_("There are no unbilled Sales Orders on this job."))
	invoice = _build_project_invoice(doc, orders)
	invoice.insert()
	refresh_project(doc.name)
	return {"sales_invoice": invoice.name}


@frappe.whitelist(methods=["POST"])
def receive_payment(sales_invoice, amount=None, mode_of_payment=None, reference_no=None, reference_date=None):
	_require(*BILLING_ROLES)
	invoice = _get("Sales Invoice", sales_invoice)
	if invoice.docstatus != 1:
		frappe.throw(_("Submit the invoice before receiving payment."))
	outstanding = flt(invoice.outstanding_amount)
	amount = flt(amount) if amount else outstanding
	if outstanding <= 0:
		existing = _existing_invoice_payment(invoice.name, amount)
		if existing:
			return {"payment_entry": existing, "existing": True}
		frappe.throw(_("This invoice has no outstanding amount."))
	if amount <= 0 or amount > outstanding + 0.005:
		frappe.throw(_("Payment amount must be between zero and the outstanding amount."))
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	payment = get_payment_entry(
		"Sales Invoice",
		invoice.name,
		party_amount=amount,
		bank_account=_payment_account(mode_of_payment, invoice.company),
	)
	payment.posting_date = nowdate()
	payment.reference_no = reference_no
	payment.reference_date = reference_date or nowdate()
	if mode_of_payment:
		payment.mode_of_payment = mode_of_payment
	payment.project = invoice.get("project")
	payment.insert()
	payment.submit()
	if invoice.get("project"):
		refresh_project(invoice.project)
	return {"payment_entry": payment.name}


@frappe.whitelist(methods=["POST"])
def make_receipt(payment_entry):
	_require(*BILLING_ROLES)
	payment = _get("Payment Entry", payment_entry)
	if payment.docstatus != 1 or payment.payment_type != "Receive":
		frappe.throw(_("Only a submitted Receive payment can be receipted."))
	if payment.get("custom_receipt"):
		existing = payment.custom_receipt
		if frappe.db.get_value("Receipt", existing, "docstatus") == 1:
			return {"receipt": existing, "existing": True}
		frappe.throw(
			_("Receipt {0} already exists for this payment.").format(
				frappe.bold(existing)
			)
		)
	receipt = _make_receipt(payment)
	return {"receipt": receipt.name}


@frappe.whitelist(methods=["POST"])
def hand_over(
	project,
	odometer_out,
	delivered_to=None,
	warranty_days=None,
	warranty_note=None,
	next_service_date=None,
	next_service_km=None,
):
	_require(*HANDOVER_ROLES)
	doc = _get("Project", project, "write")
	if doc.get("job_closed"):
		frappe.throw(_("This job is already closed."))
	refresh_project(doc.name)
	doc.reload()
	outcome = _handover_outcome(doc)
	_validate_handover(doc, outcome, odometer_out, warranty_days)
	if outcome == "Stopped":
		garage_billing.close_residual_orders(doc.name)
	_apply_handover(
		doc,
		outcome,
		odometer_out,
		delivered_to,
		warranty_days,
		warranty_note,
		next_service_date,
		next_service_km,
	)
	return {"project": doc.name, "stage": "Delivered", "outcome": outcome}


@frappe.whitelist(methods=["POST"])
def waive_fee(project, reason):
	_require("Garage Manager")
	if not reason:
		frappe.throw(_("A reason is required to waive the fee."))
	doc = _get("Project", project, "write")
	doc.fee_waived = 1
	doc.fee_waived_reason = reason
	with action():
		doc.save()
	return {"project": doc.name}


@frappe.whitelist(methods=["POST"])
def release_credit(project, reason):
	_require("Garage Manager")
	if not reason:
		frappe.throw(_("A reason is required to release the car on credit."))
	doc = _get("Project", project, "write")
	with action():
		created = release_invoices(doc, reason)
		doc.save()
	return {"project": doc.name, "released": created}


@frappe.whitelist(methods=["POST"])
def reopen(project, reason, stage="In Repair"):
	_require("Garage Manager")
	if not reason:
		frappe.throw(_("A reason is required to reopen the job."))
	if stage not in ("In Repair", "Ready"):
		frappe.throw(_("Reopen into In Repair or Ready."))
	doc = _get("Project", project, "write")
	if not doc.get("job_closed"):
		frappe.throw(_("This job is not closed."))
	transition(doc, stage, comment=_("Job reopened: {0}").format(reason))
	return {"project": doc.name, "stage": stage}


def _same_checkin(job, odometer_in, complaint):
	return cint(job.odometer_in) == cint(odometer_in) and (
		(job.customer_complaint or "").strip() == (complaint or "").strip()
	)


def _existing_draft_quotation(doc, items, billing_type):
	target = _items_fingerprint(items)
	rows = frappe.get_all(
		"Quotation",
		filters={
			"project": doc.name,
			"docstatus": 0,
			"garage_billing_type": billing_type,
		},
		pluck="name",
	)
	for name in rows:
		current = frappe.get_doc("Quotation", name)
		if _items_fingerprint(current.items) == target:
			return name
	return None


def _items_fingerprint(items):
	return sorted(
		(
			row.get("item_code"),
			flt(row.get("qty") or 1),
			flt(row.get("rate")),
		)
		for row in items
	)


def _existing_invoice_payment(invoice, amount):
	rows = frappe.db.sql(
		"""
		SELECT pe.name, pe.paid_amount
		FROM `tabPayment Entry` pe
		JOIN `tabPayment Entry Reference` per ON per.parent = pe.name
		WHERE pe.docstatus = 1 AND pe.payment_type = 'Receive'
		  AND per.reference_doctype = 'Sales Invoice'
		  AND per.reference_name = %s
		""",
		invoice,
		as_dict=True,
	)
	return _match_payment(rows, amount)


def _existing_so_payment(order, amount):
	rows = frappe.db.sql(
		"""
		SELECT pe.name, pe.paid_amount
		FROM `tabPayment Entry` pe
		JOIN `tabPayment Entry Reference` per ON per.parent = pe.name
		WHERE pe.docstatus = 1 AND pe.payment_type = 'Receive'
		  AND per.reference_doctype = 'Sales Order'
		  AND per.reference_name = %s
		""",
		order,
		as_dict=True,
	)
	return _match_payment(rows, amount)


def _match_payment(rows, amount):
	for row in rows:
		if abs(flt(row.paid_amount) - flt(amount)) <= 0.005:
			return row.name
	return rows[0].name if len(rows) == 1 else None


def _validate_invoice_gate(doc):
	if doc.garage_stage != "Ready":
		frappe.throw(_("Invoice only a Ready job."))
	stopped = doc.job_outcome == "Stopped"
	if not stopped and doc.qc_result != "Passed":
		frappe.throw(_("Pass the quality check before invoicing."))
	if not stopped and garage_approvals.pending_lines(doc.name):
		frappe.throw(_("Approve or decline every quotation line before invoicing."))


def _undecided_quotations(project):
	rows = frappe.get_all(
		"Quotation",
		filters={"project": project, "docstatus": ["<", 2]},
		fields=["name", "docstatus", "status"],
	)
	return [
		row.name
		for row in rows
		if row.docstatus == 0 or row.status not in ("Ordered", "Lost")
	]


def _unbilled_orders(project):
	return frappe.get_all(
		"Sales Order",
		filters={"project": project, "docstatus": 1, "per_billed": ["<", 99.999]},
		pluck="name",
	)


def _build_project_invoice(project, orders):
	from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

	invoice = None
	for order in orders:
		invoice = make_sales_invoice(order, target_doc=invoice)
	invoice.update_stock = 0
	invoice.project = project.name
	invoice.garage_vehicle = project.garage_vehicle
	invoice.allocate_advances_automatically = 1
	garage_billing.apply_taxes(invoice)
	return invoice


def _handover_outcome(doc):
	if doc.job_outcome == "Stopped":
		return "Stopped"
	if doc.garage_stage == "Declined":
		return "Declined"
	if doc.visit_type == "Warranty":
		return "Warranty"
	return "Repaired"


def _validate_handover(doc, outcome, odometer_out, warranty_days):
	if odometer_out in (None, ""):
		frappe.throw(_("Enter the odometer reading at handover."))
	if doc.odometer_in and flt(odometer_out) < flt(doc.odometer_in):
		frappe.throw(_("Odometer out cannot be below odometer in."))
	if outcome in ("Repaired", "Warranty") and warranty_days in (None, ""):
		frappe.throw(_("Enter the warranty days (0 for none)."))
	blockers = handover_readiness(doc, outcome)
	if blockers:
		frappe.throw(" ".join(blockers))


def _apply_handover(
	doc,
	outcome,
	odometer_out,
	delivered_to,
	warranty_days,
	warranty_note,
	next_service_date,
	next_service_km,
):
	doc.delivered_on = now_datetime()
	doc.delivered_to = delivered_to
	doc.odometer_out = cint(odometer_out)
	doc.job_outcome = outcome
	if warranty_days not in (None, ""):
		doc.warranty_days = cint(warranty_days)
	if doc.warranty_days:
		doc.warranty_until = add_days(getdate(doc.delivered_on), cint(doc.warranty_days))
	doc.warranty_note = warranty_note
	doc.next_service_date = next_service_date or _default_next_date(doc)
	doc.next_service_km = next_service_km or _default_next_km(doc, odometer_out)
	transition(doc, "Delivered", comment=_("Vehicle handed over ({0})").format(outcome))
	if outcome == "Warranty":
		garage_warranty.close_claim(
			doc, _("Warranty comeback resolved and vehicle handed over.")
		)
	_update_vehicle(doc, odometer_out)


def _has_draft_invoice(project):
	return bool(frappe.db.exists("Sales Invoice", {"project": project, "docstatus": 0}))


def _has_submitted_order(project):
	return bool(frappe.db.exists("Sales Order", {"project": project, "docstatus": 1}))


def _all_orders_billed(project):
	orders = frappe.get_all(
		"Sales Order",
		filters={"project": project, "docstatus": 1},
		fields=["name", "per_billed", "status"],
	)
	for order in orders:
		if order.status == "Closed":
			continue
		if flt(order.per_billed) < 99.99:
			return False
	return True


def _check_outstanding(doc):
	if flt(doc.total_outstanding_amount) > 0.005 and not doc.release_on_credit:
		frappe.throw(_("The job has an outstanding balance. Collect payment or release on credit."))


def _checkup_done(doc):
	return bool(
		doc.get("test_drive_done")
		or doc.get("inspection_done")
		or doc.get("computer_diagnosis_done")
		or doc.get("diagnosis_summary")
		or doc.get("findings")
	)


def _default_next_date(doc):
	days = frappe.db.get_single_value("Garage Settings", "default_service_interval_days")
	if not days:
		return None
	return add_days(getdate(doc.delivered_on), cint(days))


def _default_next_km(doc, odometer_out):
	interval = frappe.db.get_single_value("Garage Settings", "default_service_interval_km")
	if not interval or odometer_out in (None, ""):
		return None
	return cint(odometer_out) + cint(interval)


def _update_vehicle(doc, odometer_out):
	values = {}
	current = frappe.db.get_value("Garage Vehicle", doc.garage_vehicle, "current_mileage")
	if odometer_out not in (None, "") and flt(odometer_out) >= flt(current):
		values["current_mileage"] = cint(odometer_out)
	if doc.next_service_date:
		values["next_service_date"] = doc.next_service_date
		values["last_reminded_service_date"] = None
	if doc.next_service_km:
		values["next_service_km"] = cint(doc.next_service_km)
		values["last_reminded_service_km"] = 0
	if values:
		frappe.db.set_value(
			"Garage Vehicle", doc.garage_vehicle, values, update_modified=False
		)


def _seed_work_items(project):
	existing = {
		row.sales_order_item for row in project.get("work_items") or [] if row.sales_order_item
	}
	orders = frappe.get_all(
		"Sales Order", filters={"project": project.name, "docstatus": 1}, pluck="name"
	)
	added = 0
	for order in orders:
		sales_order = frappe.get_doc("Sales Order", order)
		for item in sales_order.items:
			if item.name in existing:
				continue
			project.append(
				"work_items",
				{
					"qty": item.qty,
					"description": item.item_name or item.description or item.item_code,
					"kind": _work_kind(item.item_code),
					"item": item.item_code,
					"sales_order_item": item.name,
					"done": 0,
				},
			)
			existing.add(item.name)
			added += 1
	return added


def _apply_work_items(doc, work_items):
	rows = {row.name: row for row in doc.work_items}
	for data in _rows(work_items):
		row = rows.get(data.get("name"))
		if not row:
			continue
		if "qty" in data:
			row.qty = flt(data["qty"])
		if "description" in data:
			row.description = data["description"]
		if "done" in data:
			row.done = cint(data["done"])


def _save_work_rows(doc):
	for row in doc.get("work_items") or []:
		if not row.name:
			continue
		frappe.db.set_value(
			"Garage Work Item",
			row.name,
			{
				"qty": row.qty,
				"description": row.description,
				"done": row.done,
			},
			update_modified=False,
		)


def _warn_qty_mismatch(doc):
	approved = {}
	orders = frappe.get_all(
		"Sales Order", filters={"project": doc.name, "docstatus": 1}, pluck="name"
	)
	for order in orders:
		for item in frappe.get_doc("Sales Order", order).items:
			approved[item.name] = flt(item.qty)
	mismatched = [
		row.description
		for row in doc.work_items
		if row.sales_order_item in approved and flt(row.qty) != approved[row.sales_order_item]
	]
	if mismatched:
		frappe.msgprint(
			_("Quantity differs from the approved order for: {0}. Raise an Extra Quotation "
			"for extra work, or reduce the draft invoice for less.").format(", ".join(mismatched)),
			indicator="orange",
		)


def _work_kind(item_code):
	if item_code == "Labour":
		return "Labour"
	if item_code == "Outsourced Work":
		return "Outsourced"
	if item_code == "Job Part":
		return "Part"
	return "Part" if cint(frappe.db.get_value("Item", item_code, "is_stock_item")) else "Other"


def _validate_supplier(supplier, company):
	if not supplier or not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Select a valid supplier."))
	if frappe.db.get_value("Supplier", supplier, "disabled"):
		frappe.throw(_("Supplier {0} is disabled.").format(frappe.bold(supplier)))


def _expense_account(company):
	account = frappe.db.get_value("Company", company, "default_expense_account")
	if not account:
		account = frappe.db.get_value(
			"Account", {"company": company, "root_type": "Expense", "is_group": 0}, "name"
		)
	if not account:
		frappe.throw(_("Set up an Expense account for company {0}.").format(company))
	return account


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
	price_list = _selling_price_list(project.customer)
	if price_list:
		quotation.selling_price_list = price_list
	for row in items:
		quotation.append("items", _quotation_row(row, project, price_list))
	garage_billing.apply_taxes(quotation)
	if billing_type == "Warranty" or project.visit_type == "Warranty":
		garage_warranty.apply_warranty_pricing(quotation)
	return quotation


def _quotation_row(row, project, price_list):
	item_code = row.get("item_code")
	if not item_code:
		frappe.throw(_("Every quotation row needs an item."))
	uom = frappe.db.get_value("Item", item_code, "stock_uom")
	details = _item_details_for(project, item_code, row.get("qty"), price_list)
	explicit_rate = row.get("rate") not in (None, "")
	rate = flt(row.get("rate")) if explicit_rate else flt(
		details.get("rate") or details.get("price_list_rate")
	)
	payload = {
		"item_code": item_code,
		"item_name": frappe.db.get_value("Item", item_code, "item_name"),
		"description": row.get("description")
		or details.get("description")
		or frappe.db.get_value("Item", item_code, "description"),
		"qty": flt(row.get("qty")) or 1,
		"rate": rate,
		"price_list_rate": flt(details.get("price_list_rate")),
		"uom": row.get("uom") or uom,
		"stock_uom": uom,
		"conversion_factor": flt(row.get("conversion_factor")) or 1,
	}
	for field in (
		"item_tax_template",
		"discount_percentage",
		"discount_amount",
		"margin_type",
		"margin_rate_or_amount",
		"warehouse",
	):
		if row.get(field) not in (None, ""):
			payload[field] = row[field]
	return payload


def _make_sales_order(quotation):
	order = garage_approvals.make_sales_order_from_quotation(quotation)
	order.skip_delivery_note = 1
	order.project = quotation.project
	order.garage_vehicle = quotation.garage_vehicle
	order.garage_billing_type = quotation.garage_billing_type
	garage_billing.apply_taxes(order)
	warehouse = frappe.db.get_single_value("Garage Settings", "parts_warehouse")
	for item in order.items:
		if cint(frappe.db.get_value("Item", item.item_code, "is_stock_item")):
			item.warehouse = warehouse
	order.set_warehouse = warehouse
	order.insert()
	order.submit()
	return order


def _mark_lines_declined(quotation):
	for item in quotation.items:
		item.garage_approval_status = "Declined"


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


def _selling_price_list(customer):
	price_list = None
	if customer and frappe.db.exists("Customer", customer):
		from erpnext.accounts.party import get_default_price_list

		price_list = get_default_price_list(frappe.get_cached_doc("Customer", customer))
	return price_list or frappe.db.get_single_value("Selling Settings", "selling_price_list")


def _item_details_for(project, item_code, qty, price_list):
	from erpnext.stock.get_item_details import get_item_details

	currency = frappe.db.get_value("Company", project.company, "default_currency")
	price_list_currency = (
		frappe.db.get_value("Price List", price_list, "currency") if price_list else currency
	)
	plc_conversion_rate = 1
	if price_list_currency and price_list_currency != currency:
		from erpnext.setup.utils import get_exchange_rate

		plc_conversion_rate = (
			get_exchange_rate(price_list_currency, currency, nowdate()) or 1
		)
	return get_item_details(
		{
			"item_code": item_code,
			"customer": project.customer,
			"company": project.company,
			"currency": currency,
			"conversion_rate": 1,
			"price_list": price_list,
			"selling_price_list": price_list,
			"price_list_currency": price_list_currency or currency,
			"plc_conversion_rate": plc_conversion_rate,
			"doctype": "Quotation",
			"transaction_date": nowdate(),
			"qty": flt(qty) or 1,
			"uom": frappe.db.get_value("Item", item_code, "stock_uom"),
		}
	)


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
