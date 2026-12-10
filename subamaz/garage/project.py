import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime, nowdate

STAGE_FLAG = "garage_stage_action"
OPEN_STATUSES = ("Open", "On hold")
CLOSED_STATUSES = ("Completed", "Cancelled")

# Allowed stage moves. Only whitelisted job actions change the stage.
TRANSITIONS = {
	"Received": {"Check-up", "Quoted", "Cancelled"},
	"Check-up": {"Quoted", "Declined", "Cancelled"},
	"Quoted": {"Approved", "Declined", "Cancelled"},
	"Approved": {"In Repair", "Ready", "Delivered"},
	"In Repair": {"Quality Check", "Ready", "Delivered"},
	"Quality Check": {"Ready", "In Repair"},
	"Ready": {"Delivered", "In Repair"},
	"Declined": {"Delivered"},
	"Delivered": {"In Repair", "Ready"},
	"Cancelled": set(),
}


def validate(doc, method=None):
	if not is_garage_job(doc):
		return
	set_defaults(doc)
	validate_visit(doc)
	guard_stage(doc)


def after_insert(doc, method=None):
	sync_active_project(doc)


def on_update(doc, method=None):
	sync_active_project(doc)


def on_trash(doc, method=None):
	clear_active_project(doc)


def is_garage_job(doc):
	if doc.get("garage_vehicle") or doc.get("garage_stage"):
		return True
	return doc.get("project_type") == _settings_project_type()


def set_defaults(doc):
	settings = frappe.get_single("Garage Settings")
	if not doc.get("project_type"):
		doc.project_type = settings.project_type or "Vehicle Repair"
	if settings.company:
		# Garage jobs always use the garage company, never the operator's default.
		doc.company = settings.company
	if not doc.get("cost_center") and settings.cost_center:
		doc.cost_center = settings.cost_center
	doc.percent_complete_method = "Manual"
	if not doc.get("naming_series"):
		doc.naming_series = settings.job_naming_series or "JOB-.YYYY.-.####"
	if not doc.get("garage_stage"):
		doc.garage_stage = "Received"
	if not doc.get("received_on"):
		doc.received_on = now_datetime()
	if not doc.get("visit_type"):
		doc.visit_type = "New Repair"


def validate_visit(doc):
	if not doc.get("garage_vehicle"):
		frappe.throw(_("Select the vehicle for this garage job."))
	if doc.get("visit_type") not in ("Rework", "Warranty"):
		return
	if not doc.get("rework_of"):
		frappe.throw(_("Rework and warranty visits need the previous job in Rework Of."))
	ref = frappe.db.get_value(
		"Project", doc.rework_of, ["status", "garage_vehicle"], as_dict=True
	)
	if not ref:
		frappe.throw(_("Previous job {0} not found.").format(frappe.bold(doc.rework_of)))
	if ref.status != "Completed":
		frappe.throw(_("The previous job must be completed."))
	if ref.garage_vehicle != doc.garage_vehicle:
		frappe.throw(_("The previous job belongs to another vehicle."))


def guard_stage(doc):
	if doc.is_new():
		return
	old = frappe.db.get_value("Project", doc.name, "garage_stage")
	new = doc.garage_stage
	if old == new:
		return
	if not frappe.flags.get(STAGE_FLAG):
		frappe.throw(_("Garage stage changes only through job actions."))
	validate_transition(old, new)


def validate_transition(old, new):
	if new not in TRANSITIONS.get(old, set()):
		frappe.throw(
			_("Cannot move the job from {0} to {1}.").format(frappe.bold(old), frappe.bold(new))
		)


def set_stage(project, stage, ignore_permissions=False):
	"""Change the stage through an action. Every API must use this."""
	doc = project if isinstance(project, Document) else frappe.get_doc("Project", project)
	validate_transition(doc.garage_stage, stage)
	frappe.flags[STAGE_FLAG] = True
	try:
		doc.garage_stage = stage
		doc.save(ignore_permissions=ignore_permissions)
	finally:
		frappe.flags[STAGE_FLAG] = False


def make_project_name(garage_vehicle, customer, received_on=None):
	registration = frappe.db.get_value("Garage Vehicle", garage_vehicle, "registration_number")
	customer_name = frappe.db.get_value("Customer", customer, "customer_name")
	day = getdate(received_on).isoformat() if received_on else nowdate()
	base = f"{registration or garage_vehicle} · {customer_name or customer} · {day}"
	candidate, index = base, 2
	while frappe.db.exists("Project", {"project_name": candidate}):
		candidate = f"{base} #{index}"
		index += 1
	return candidate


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


def _settings_project_type():
	return frappe.db.get_single_value("Garage Settings", "project_type") or "Vehicle Repair"
