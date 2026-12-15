import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from subamaz.garage import permissions

CREDIT_FIELD = "garage_credit_releases"
TOLERANCE = 0.005


def outstanding_invoices(doc):
	rows = frappe.db.sql(
		"""
		SELECT si.name, si.outstanding_amount * si.conversion_rate AS outstanding
		FROM `tabSales Invoice` si
		WHERE si.docstatus = 1
		  AND si.company = %(company)s
		  AND si.outstanding_amount > %(tolerance)s
		  AND (
			si.project = %(project)s
			OR EXISTS (
				SELECT 1 FROM `tabSales Invoice Item` sii
				WHERE sii.parent = si.name AND sii.project = %(project)s
			)
		  )
		""",
		{
			"company": doc.company,
			"project": doc.name,
			"tolerance": TOLERANCE,
		},
		as_dict=True,
	)
	return rows


def covered_amount(doc, invoice):
	total = 0.0
	for row in doc.get(CREDIT_FIELD) or []:
		if row.sales_invoice == invoice:
			total += flt(row.approved_outstanding_amount)
	return total


def uncovered_invoices(doc):
	return [
		row
		for row in outstanding_invoices(doc)
		if flt(row.outstanding) - covered_amount(doc, row.name) > TOLERANCE
	]


def outstanding_total(doc):
	return sum(flt(row.outstanding) for row in outstanding_invoices(doc))


def policy_short_circuits(doc, outcome):
	"""Facts that make a handover impossible regardless of payment."""
	blockers = []
	project = doc.name
	if outcome in ("Repaired", "Warranty"):
		if doc.qc_result != "Passed":
			blockers.append(_("Pass the quality check before handover."))
		if not has_submitted_order(project):
			blockers.append(_("The job has no approved Sales Order."))
		if has_draft_invoice(project):
			blockers.append(_("Submit or delete the draft invoice before handover."))
		if not all_orders_billed(project):
			blockers.append(_("Every Sales Order must be fully billed before handover."))
		if outcome == "Warranty" and not permissions.has_any(permissions.MANAGER_ROLES):
			blockers.append(_("A warranty handover needs Garage Manager confirmation."))
	elif outcome == "Stopped":
		if has_draft_invoice(project):
			blockers.append(_("Submit or delete the draft invoice before handover."))
	elif outcome == "Declined":
		if has_draft_invoice(project):
			blockers.append(_("Submit or delete the draft invoice before handover."))
	return blockers


def payment_blockers(doc, outcome):
	if outcome == "Declined" and (not checkup_done(doc) or doc.fee_waived):
		return []
	return uncovered_invoices(doc)


def handover_readiness(doc, outcome):
	"""All server-side blockers for handing a job over in `outcome`."""
	blockers = list(policy_short_circuits(doc, outcome))
	blockers.extend(stock_blockers(doc, outcome))
	blockers.extend(task_blockers(doc, outcome))
	uncovered = payment_blockers(doc, outcome)
	if uncovered:
		names = ", ".join(row.name for row in uncovered)
		blockers.append(
			_(
				"Collect payment or record a credit release for outstanding invoices: {0}."
			).format(frappe.bold(names))
		)
	return blockers


def task_blockers(doc, outcome):
	if outcome not in ("Repaired", "Warranty", "Stopped"):
		return []
	from subamaz.garage import tasks

	incomplete = tasks.incomplete_tasks(doc.name)
	if not incomplete:
		return []
	return [
		_("Complete or cancel garage tasks before handover: {0}.").format(
			", ".join(row.subject for row in incomplete)
		)
	]


def stock_blockers(doc, outcome):
	blockers = []
	drafts = frappe.get_all(
		"Stock Entry",
		filters={
			"project": doc.name,
			"docstatus": 0,
			"purpose": ["in", ["Material Issue", "Material Receipt"]],
		},
		pluck="name",
	)
	if drafts:
		blockers.append(
			_("Submit or cancel draft stock documents: {0}.").format(", ".join(drafts))
		)
	if outcome in ("Repaired", "Warranty", "Stopped"):
		unissued = [
			row.description
			for row in doc.get("work_items") or []
			if _is_unissued_stock_row(row)
		]
		if unissued:
			blockers.append(
				_("Issue fitted parts through a Stock Entry: {0}.").format(
					", ".join(unissued)
				)
			)
	return blockers


def _is_unissued_stock_row(row):
	if row.kind != "Part" or not row.item:
		return False
	if not frappe.db.get_value("Item", row.item, "is_stock_item"):
		return False
	return flt(row.issued_qty) <= TOLERANCE


def release_invoices(doc, reason):
	"""Append scoped credit releases covering every uncovered invoice."""
	user = frappe.session.user
	released_on = now_datetime()
	created = 0
	for invoice in uncovered_invoices(doc):
		doc.append(
			CREDIT_FIELD,
			{
				"sales_invoice": invoice.name,
				"approved_outstanding_amount": flt(invoice.outstanding),
				"reason": reason,
				"released_by": user,
				"released_on": released_on,
			},
		)
		created += 1
	doc.release_on_credit = 1
	doc.release_reason = reason
	doc.released_by = user
	return created


def has_draft_invoice(project):
	return bool(frappe.db.exists("Sales Invoice", {"project": project, "docstatus": 0}))


def submitted_orders(project):
	return frappe.get_all(
		"Sales Order",
		filters={"project": project, "docstatus": 1},
		fields=["name", "per_billed", "status"],
	)


def has_submitted_order(project):
	return bool(submitted_orders(project))


def all_orders_billed(project):
	for order in submitted_orders(project):
		if order.status == "Closed":
			continue
		if flt(order.per_billed) < 99.99:
			return False
	return True


def checkup_done(doc):
	return bool(
		doc.get("test_drive_done")
		or doc.get("inspection_done")
		or doc.get("computer_diagnosis_done")
		or doc.get("diagnosis_summary")
		or doc.get("findings")
	)
