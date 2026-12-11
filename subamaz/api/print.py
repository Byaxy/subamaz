import frappe


def gate_pass_allowed(project):
	doc = frappe.get_doc("Project", project)
	return bool(doc.job_closed and doc.garage_stage == "Delivered")


def job_receipts(project):
	rows = frappe.db.sql(
		"""
		SELECT DISTINCT custom_receipt
		FROM `tabPayment Entry`
		WHERE project = %s AND docstatus = 1 AND IFNULL(custom_receipt, '') != ''
		""",
		project,
	)
	return [row[0] for row in rows]
