import frappe
from frappe.utils import flt


def on_sales_invoice_change(doc, method=None):
	for project in projects_for_invoice(doc):
		refresh_project(project)


def on_payment_entry_change(doc, method=None):
	if method == "on_cancel":
		from subamaz.garage.receipt_integrity import guard_payment_entry_cancel

		guard_payment_entry_cancel(doc)
	if doc.get("project"):
		refresh_project(doc.project)


def on_purchase_invoice_change(doc, method=None):
	projects = {doc.get("project")}
	projects.update(item.get("project") for item in doc.get("items") or [])
	for project in projects:
		if project:
			refresh_project(project)


def on_expense_change(doc, method=None):
	if doc.get("project"):
		refresh_project(doc.project)


def projects_for_invoice(doc):
	projects = {doc.get("project")}
	projects.update(item.get("project") for item in doc.get("items") or [])
	return {project for project in projects if project}


def refresh_project(project_name):
	if not project_name or not frappe.db.exists("Project", project_name):
		return
	project = frappe.get_doc("Project", project_name)
	_refresh_costing(project)
	billed, outstanding = _payment_totals(project_name)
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


def _refresh_costing(project):
	project.set_consumed_material_cost()
	project.update_costing()
	project.db_update()


def _payment_totals(project_name):
	row = frappe.db.sql(
		"""
		SELECT
			COALESCE(SUM(si.grand_total), 0) AS billed,
			COALESCE(SUM(si.outstanding_amount), 0) AS outstanding
		FROM `tabSales Invoice` si
		WHERE si.docstatus = 1
			AND (
				si.project = %(project)s
				OR EXISTS (
					SELECT 1 FROM `tabSales Invoice Item` sii
					WHERE sii.parent = si.name AND sii.project = %(project)s
				)
			)
		""",
		{"project": project_name},
		as_dict=True,
	)[0]
	return flt(row.billed), flt(row.outstanding)


def _other_direct_cost(project_name):
	total = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(amount), 0)
		FROM `tabExpense`
		WHERE project = %s AND docstatus = 1 AND payment_type = 'Direct Payment'
		""",
		project_name,
	)
	return flt(total[0][0])


def _payment_status(billed, outstanding):
	if billed and outstanding <= 0.005:
		return "Paid"
	if billed and outstanding < billed:
		return "Partly Paid"
	return "Unpaid"
