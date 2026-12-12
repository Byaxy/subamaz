import frappe
from frappe.utils import flt

TOLERANCE = 0.005


def on_sales_invoice_change(doc, method=None):
	for project in projects_for_invoice(doc):
		refresh_project(project)


def on_payment_entry_change(doc, method=None):
	if method == "on_cancel":
		from subamaz.garage.receipt_integrity import guard_payment_entry_cancel

		guard_payment_entry_cancel(doc)
	if doc.get("project"):
		refresh_project(doc.project)


def on_payment_entry_update(doc, method=None):
	if doc.get("project") and doc.docstatus == 1:
		refresh_project(doc.project)


def on_purchase_invoice_change(doc, method=None):
	projects = {doc.get("project")}
	projects.update(item.get("project") for item in doc.get("items") or [])
	_refresh_many(projects)


def on_purchase_receipt_change(doc, method=None):
	projects = {doc.get("project")}
	projects.update(item.get("project") for item in doc.get("items") or [])
	_refresh_many(projects)


def on_expense_change(doc, method=None):
	if doc.get("project"):
		refresh_project(doc.project)


def on_landed_cost_change(doc, method=None):
	projects = set()
	for item in doc.get("items") or []:
		projects.add(item.get("project"))
	_refresh_many(projects)


def projects_for_invoice(doc):
	projects = {doc.get("project")}
	projects.update(item.get("project") for item in doc.get("items") or [])
	return {project for project in projects if project}


def _refresh_many(projects):
	for project in projects:
		if project:
			refresh_project(project)


def refresh_project(project_name):
	if not project_name or not frappe.db.exists("Project", project_name):
		return
	project = frappe.get_doc("Project", project_name)
	_refresh_costing(project)
	billed, outstanding = _payment_totals(project_name, project.company)
	other_direct = _other_direct_cost(project_name)
	project.db_set(
		{
			"total_outstanding_amount": outstanding,
			"payment_status": _payment_status(billed, outstanding),
			"other_direct_cost": other_direct,
			"job_profit": flt(project.gross_margin) - flt(other_direct),
		},
		update_modified=False,
	)


def scheduled_refresh():
	projects = frappe.get_all(
		"Project",
		filters={"garage_vehicle": ["!=", ""]},
		pluck="name",
		limit_page_length=0,
	)
	for project in projects:
		refresh_project(project)


def _refresh_costing(project):
	project.set_consumed_material_cost()
	project.update_costing()
	project.db_update()


def _payment_totals(project_name, company):
	"""Revenue and outstanding allocated by item Project, not whole invoices."""
	rows = frappe.db.sql(
		"""
		SELECT si.name, si.project AS header_project, si.base_grand_total,
		       si.outstanding_amount * si.conversion_rate AS outstanding,
		       COALESCE(SUM(sii.base_amount), 0) AS total_amount,
		       COALESCE(SUM(CASE WHEN sii.project = %(project)s THEN sii.base_amount ELSE 0 END), 0)
		           AS own_amount
		FROM `tabSales Invoice` si
		JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
		WHERE si.docstatus = 1 AND si.company = %(company)s
		GROUP BY si.name, si.project, si.base_grand_total, si.outstanding_amount, si.conversion_rate
		HAVING si.project = %(project)s OR own_amount > %(tolerance)s
		""",
		{"project": project_name, "company": company, "tolerance": TOLERANCE},
		as_dict=True,
	)
	billed = 0.0
	outstanding = 0.0
	for row in rows:
		if row.header_project == project_name:
			share = 1.0
		else:
			share = flt(row.own_amount) / flt(row.total_amount) if flt(row.total_amount) else 0.0
		billed += flt(row.base_grand_total) * share
		outstanding += flt(row.outstanding) * share
	return billed, outstanding


def _other_direct_cost(project_name):
	"""Direct-payment expenses that are not capitalised through a Landed Cost Voucher."""
	total = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(amount), 0)
		FROM `tabExpense`
		WHERE project = %s AND docstatus = 1 AND payment_type = 'Direct Payment'
		  AND IFNULL(is_accompanying, 0) = 0
		  AND IFNULL(landed_cost_voucher, '') = ''
		""",
		project_name,
	)
	return flt(total[0][0])


def _payment_status(billed, outstanding):
	if billed and outstanding <= TOLERANCE:
		return "Paid"
	if billed and outstanding < billed:
		return "Partly Paid"
	return "Unpaid"
