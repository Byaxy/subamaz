from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

ACTION_FLAG = "garage_action"
OPEN_STATUSES = ("Open", "On hold")
CLOSED_STATUSES = ("Completed", "Cancelled")

# Allowed stage moves. Only the transition service changes the stage.
TRANSITIONS = {
	"Received": {"Check-up", "Quoted", "Cancelled"},
	"Check-up": {"Quoted", "Declined", "Cancelled"},
	"Quoted": {"Approved", "Declined", "Cancelled", "Check-up", "Received"},
	"Approved": {"In Repair", "Ready", "Delivered"},
	"In Repair": {"Quality Check", "Ready", "Delivered"},
	"Quality Check": {"Ready", "In Repair"},
	"Ready": {"Delivered", "In Repair"},
	"Declined": {"Delivered"},
	"Delivered": {"In Repair", "Ready"},
	"Cancelled": set(),
}

# Single source of truth for the derived job state.
STAGE_STATE = {
	"Received": {"status": "Open", "percent_complete": 5, "job_closed": 0},
	"Check-up": {"status": "Open", "percent_complete": 10, "job_closed": 0},
	"Quoted": {"status": "Open", "percent_complete": 20, "job_closed": 0},
	"Declined": {"status": "Open", "percent_complete": 20, "job_closed": 0},
	"Approved": {"status": "Open", "percent_complete": 30, "job_closed": 0},
	"In Repair": {"status": "Open", "percent_complete": 50, "job_closed": 0},
	"Quality Check": {"status": "Open", "percent_complete": 80, "job_closed": 0},
	"Ready": {"status": "Open", "percent_complete": 90, "job_closed": 0},
	"Delivered": {"status": "Completed", "percent_complete": 100, "job_closed": 1},
	"Cancelled": {"status": "Cancelled", "percent_complete": 0, "job_closed": 1},
}

HEADER_DOCTYPES = (
	"Quotation",
	"Sales Order",
	"Sales Invoice",
	"Delivery Note",
	"Purchase Order",
	"Purchase Receipt",
	"Purchase Invoice",
	"Stock Entry",
	"Payment Entry",
	"Expense",
)
CHILD_TABLES = (
	"Sales Order Item",
	"Sales Invoice Item",
	"Delivery Note Item",
	"Purchase Order Item",
	"Purchase Receipt Item",
	"Purchase Invoice Item",
	"Stock Entry Detail",
)


def in_action():
	return bool(frappe.flags.get(ACTION_FLAG))


@contextmanager
def action():
	"""Scope the internal action flag around a permitted server mutation."""
	previous = frappe.flags.get(ACTION_FLAG)
	frappe.flags[ACTION_FLAG] = True
	try:
		yield
	finally:
		frappe.flags[ACTION_FLAG] = previous


def validate_transition(old, new):
	if new not in TRANSITIONS.get(old, set()):
		frappe.throw(
			_("Cannot move the job from {0} to {1}.").format(frappe.bold(old), frappe.bold(new))
		)


def transition(doc, stage, *, comment=None, reason=None, ignore_permissions=False):
	"""Move a garage Project to `stage` and derive its complete state atomically."""
	doc = doc if isinstance(doc, Document) else frappe.get_doc("Project", doc)
	validate_transition(doc.garage_stage, stage)
	if stage == "Cancelled":
		_guard_cancel(doc)
	state = STAGE_STATE[stage]
	frappe.flags[ACTION_FLAG] = True
	try:
		doc.garage_stage = stage
		doc.stage_changed_on = now_datetime()
		doc.status = state["status"]
		doc.percent_complete = state["percent_complete"]
		doc.job_closed = state["job_closed"]
		doc.save(ignore_permissions=ignore_permissions)
	finally:
		frappe.flags[ACTION_FLAG] = False
	text = comment or reason
	if text:
		doc.add_comment("Comment", text=text)
	return doc


def set_stage(project, stage, ignore_permissions=False):
	"""Backward-compatible wrapper used by command modules."""
	return transition(
		project, stage, ignore_permissions=ignore_permissions
	)


def _guard_cancel(doc):
	refs = submitted_references(doc.name)
	if refs:
		frappe.throw(
			_("This job has submitted documents ({0}); it cannot be cancelled.").format(
				", ".join(sorted(set(refs)))
			)
		)


def submitted_references(project):
	"""Header and item-level submitted links to a Project."""
	refs = []
	for doctype in HEADER_DOCTYPES:
		meta = frappe.get_meta(doctype)
		if meta.has_field("project") and frappe.db.exists(
			doctype, {"project": project, "docstatus": 1}
		):
			refs.append(doctype)
	for child in CHILD_TABLES:
		meta = frappe.get_meta(child)
		if meta.has_field("project") and frappe.db.exists(
			child, {"project": project, "docstatus": 1}
		):
			refs.append(child)
	return refs


def sync_active_project(doc):
	vehicle = doc.get("garage_vehicle")
	if not vehicle:
		return
	if doc.status in CLOSED_STATUSES:
		clear_active_project(doc)
	elif doc.status in OPEN_STATUSES:
		frappe.db.set_value(
			"Garage Vehicle", vehicle, "active_project", doc.name, update_modified=False
		)


def clear_active_project(doc):
	vehicle = doc.get("garage_vehicle")
	if not vehicle:
		return
	if frappe.db.get_value("Garage Vehicle", vehicle, "active_project") == doc.name:
		frappe.db.set_value(
			"Garage Vehicle", vehicle, "active_project", None, update_modified=False
		)
