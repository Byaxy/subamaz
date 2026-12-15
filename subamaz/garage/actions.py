import frappe
from frappe.model.document import Document

from subamaz.garage import credits, permissions, quoting

WORKING_STAGES = ("Approved", "In Repair", "Quality Check", "Ready")


def get_job_actions(project):
	doc = project if isinstance(project, Document) else _load(project)
	actions = []

	def add(
		name,
		label,
		roles,
		*,
		group="Garage",
		primary=False,
		enabled=True,
		blocking_reason=None,
		required_input=None,
	):
		visible = permissions.has_any(roles)
		actions.append(
			{
				"name": name,
				"label": label,
				"group": group,
				"primary": primary,
				"visible": visible,
				"enabled": bool(enabled and visible),
				"blocking_reason": blocking_reason if not enabled else None,
				"required_input": required_input,
			}
		)

	stage = doc.garage_stage
	closed = bool(doc.job_closed)

	if closed:
		add(
			"reopen",
			"Reopen Job",
			permissions.MANAGER_ROLES,
			group="Manager",
			primary=True,
			required_input="reason, stage",
		)
		return actions

	if stage == "Received":
		add("start_checkup", "Start Check-up", permissions.CHECKIN_ROLES, primary=True)
	if stage in ("Received", "Check-up"):
		if quoting.open_draft(doc.name, "Repair"):
			add("open_draft_quotation", "Open Draft Quotation", permissions.QUOTE_ROLES)
		else:
			add("make_quotation", "Make Quotation", permissions.QUOTE_ROLES)
	if stage == "Quoted":
		add("approve", "Record Approval", permissions.QUOTE_ROLES)
		add("decline", "Record Decline", permissions.QUOTE_ROLES)
	if stage in WORKING_STAGES:
		if quoting.open_draft(doc.name, "Extra Work"):
			add("open_extra_draft", "Open Extra Draft", permissions.QUOTE_ROLES)
		else:
			add("extra_quotation", "Extra Quotation", permissions.QUOTE_ROLES)
	if stage in ("Received", "Check-up", *WORKING_STAGES):
		add(
			"apply_service_template",
			"Service Template",
			permissions.QUOTE_ROLES,
			enabled=_has_active("Garage Service Template"),
			blocking_reason="Create an active Garage Service Template first.",
		)
	if stage in ("Received", "Check-up", "In Repair"):
		add("save_checkup", "Check-up", permissions.INSPECTION_ROLES)
		add(
			"apply_inspection_template",
			"Inspection Template",
			permissions.INSPECTION_ROLES,
			enabled=_has_active("Garage Inspection Template"),
			blocking_reason="Create an active Garage Inspection Template first.",
		)
	if _has_findings(doc) and _draft_quotation(doc.name):
		add("add_findings_to_quotation", "Findings to Quotation", permissions.QUOTE_ROLES)
	if doc.get("warranty_claim"):
		add("open_warranty_claim", "Warranty Claim", permissions.HANDOVER_ROLES)
	if stage in ("Received", "Check-up", "Quoted"):
		add(
			"cancel_checkin",
			"Cancel Check-in",
			permissions.CHECKIN_ROLES,
			blocking_reason=None,
		)
	if stage in ("Approved", "In Repair"):
		add(
			"start_work",
			"Start Work",
			permissions.START_ROLES,
			enabled=credits.has_submitted_order(doc.name),
			blocking_reason="Approve a Sales Order before starting work.",
		)
	if stage in ("In Repair", "Quality Check"):
		add("save_work_items", "Save Work", permissions.WORK_ROLES)
	if stage == "In Repair":
		done = bool(doc.work_items) and all(row.done for row in doc.work_items)
		add(
			"work_done",
			"Work Done",
			permissions.WORK_ROLES,
			primary=True,
			enabled=bool(doc.technician) and done,
			blocking_reason="Assign a technician and tick every work item.",
		)
	if stage == "Quality Check":
		add("qc_pass", "QC Pass", permissions.QC_ROLES, primary=True)
		add("qc_fail", "QC Fail", permissions.QC_ROLES, required_input="qc_notes")
	if stage == "Declined":
		add("checkup_fee_invoice", "Check-up Fee Invoice", permissions.BILLING_ROLES)
		add("waive_fee", "Waive Fee", permissions.MANAGER_ROLES, group="Manager")
	if stage in WORKING_STAGES:
		add(
			"receive_deposit",
			"Receive Deposit",
			permissions.BILLING_ROLES,
			enabled=credits.has_submitted_order(doc.name),
			blocking_reason="Approve a Sales Order before taking a deposit.",
		)
		add("buy_part", "Buy Part", permissions.BUY_ROLES)
		add("request_parts", "Request Parts", permissions.WORK_ROLES)
		add("issue_parts", "Issue Parts", permissions.START_ROLES)
		add("return_parts", "Return Parts", permissions.START_ROLES)
		add("log_time", "Log Time", permissions.WORK_ROLES)
		add("add_task", "Add Task", permissions.START_ROLES)
	if stage == "Ready":
		ready, reason = _invoice_ready(doc)
		add(
			"make_invoice",
			"Make Invoice",
			permissions.BILLING_ROLES,
			primary=True,
			enabled=ready,
			blocking_reason=reason,
		)
		add("receive_payment", "Receive Payment", permissions.BILLING_ROLES)
		add("make_receipt", "Make Receipt", permissions.BILLING_ROLES)
	if stage in ("Approved", "In Repair"):
		add("stop_job", "Stop Job", permissions.MANAGER_ROLES, group="Manager")
	if stage in ("Ready", "Declined"):
		outcome = _handover_outcome(doc)
		blockers = credits.handover_readiness(doc, outcome)
		add(
			"hand_over",
			"Hand Over",
			permissions.HANDOVER_ROLES,
			primary=stage == "Ready",
			enabled=not blockers,
			blocking_reason=" ".join(blockers) or None,
		)
	if stage in WORKING_STAGES:
		add("release_credit", "Release on Credit", permissions.MANAGER_ROLES, group="Manager")
	return actions


def _has_active(doctype):
	return bool(frappe.db.exists(doctype, {"active": 1}))


def _has_findings(doc):
	return bool(doc.get("findings"))


def _draft_quotation(project):
	return frappe.db.get_value("Quotation", {"project": project, "docstatus": 0}, "name")


def _invoice_ready(doc):
	if doc.job_outcome == "Stopped":
		return True, None
	if doc.qc_result != "Passed":
		return False, "Pass the quality check before invoicing."
	from subamaz.garage import approvals

	if approvals.pending_lines(doc.name):
		return False, "Approve or decline every quotation line before invoicing."
	if not _unbilled_orders(doc.name):
		return False, "There are no unbilled Sales Orders on this job."
	return True, None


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


def _handover_outcome(doc):
	if doc.job_outcome == "Stopped":
		return "Stopped"
	if doc.garage_stage == "Declined":
		return "Declined"
	if doc.visit_type == "Warranty":
		return "Warranty"
	return "Repaired"


def _load(project):
	return frappe.get_doc("Project", project)
