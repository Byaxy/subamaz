import base64
import mimetypes

import frappe
from frappe.utils.file_manager import get_file


def get_manager_signature():
	"""Return the manager signature as a data URI so the file can stay private."""
	file_url = frappe.db.get_single_value("Garage Settings", "manager_signature")
	if not file_url:
		return ""
	try:
		filename, content = get_file(file_url)
	except Exception:
		return ""
	if isinstance(content, str):
		content = content.encode()
	mime = mimetypes.guess_type(filename or file_url)[0] or "image/png"
	encoded = base64.b64encode(content).decode()
	return f"data:{mime};base64,{encoded}"


def get_manager_name():
	return frappe.db.get_single_value("Garage Settings", "manager_name") or ""


def signature_src(value):
	if not value:
		return ""
	value = str(value)
	return value if value.startswith("data:") else f"data:image/png;base64,{value}"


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


def checkup_signed(doc):
	return bool(doc.get("diagnosis_summary"))
