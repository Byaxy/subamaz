import frappe
from frappe import _

from subamaz.garage import deferred
from subamaz.garage.transitions import transition


def open_draft(project, billing_type="Repair"):
	return frappe.db.get_value(
		"Quotation",
		{
			"project": project,
			"docstatus": 0,
			"garage_billing_type": billing_type,
		},
		"name",
	)


def on_quotation_submit(doc, method=None):
	sync_stage(doc)


def on_quotation_cancel(doc, method=None):
	deferred.reopen_for_quotation(doc.name)
	revert_stage(doc)


def sync_stage(quotation):
	project_name = quotation.get("project")
	if not project_name or _is_extra(quotation):
		return
	if not frappe.db.exists("Project", project_name):
		return
	project = frappe.get_doc("Project", project_name)
	if project.garage_stage not in ("Received", "Check-up"):
		return
	transition(
		project,
		"Quoted",
		comment=_("Quotation {0} submitted").format(quotation.name),
	)


def revert_stage(quotation):
	project_name = quotation.get("project")
	if not project_name or _is_extra(quotation):
		return
	if not frappe.db.exists("Project", project_name):
		return
	waiting = frappe.get_all(
		"Quotation",
		filters={
			"project": project_name,
			"docstatus": 1,
			"garage_billing_type": ["!=", "Extra Work"],
			"status": ["not in", ["Lost"]],
		},
		pluck="name",
	)
	if waiting:
		return
	project = frappe.get_doc("Project", project_name)
	if project.garage_stage != "Quoted":
		return
	target = "Check-up" if _checkup_done(project) else "Received"
	transition(
		project,
		target,
		comment=_("Quotation {0} cancelled; returned to {1}").format(
			quotation.name, target
		),
	)


def _is_extra(quotation):
	return quotation.get("garage_billing_type") == "Extra Work"


def _checkup_done(doc):
	return bool(
		doc.get("test_drive_done")
		or doc.get("inspection_done")
		or doc.get("computer_diagnosis_done")
		or doc.get("diagnosis_summary")
		or doc.get("findings")
	)
