import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime, nowdate

from subamaz.garage.transitions import (
	ACTION_FLAG as STAGE_FLAG,
)
from subamaz.garage.transitions import (
	TRANSITIONS,
	clear_active_project,
	in_action,
	set_stage,
	submitted_references,
	sync_active_project,
	transition,
	validate_transition,
)

OPEN_STATUSES = ("Open", "On hold")
CLOSED_STATUSES = ("Completed", "Cancelled")

STATE_FIELDS = ("status", "percent_complete", "job_closed")
OWNED_FIELDS = (
	"payment_status",
	"total_outstanding_amount",
	"other_direct_cost",
	"job_profit",
	"fee_waived",
	"fee_waived_reason",
	"release_on_credit",
	"release_reason",
	"released_by",
)
IDENTITY_FIELDS = ("garage_vehicle", "customer", "visit_type", "rework_of")
HANDOVER_FIELDS = (
	"delivered_on",
	"delivered_to",
	"odometer_out",
	"job_outcome",
	"warranty_days",
	"warranty_note",
	"warranty_until",
	"next_service_date",
	"next_service_km",
)
CHILD_TABLES = ("work_items", "findings", "photos")

__all__ = [
	"STAGE_FLAG",
	"TRANSITIONS",
	"is_garage_job",
	"make_project_name",
	"set_stage",
	"transition",
	"validate",
	"validate_transition",
]


def validate(doc, method=None):
	if not is_garage_job(doc):
		_clear_stray_stage(doc)
		return
	set_defaults(doc)
	validate_visit(doc)
	before = doc.get_doc_before_save()
	if before is None:
		return
	guard_stage(doc, before)
	guard_fields(doc, before)
	guard_closed(doc, before)
	_validate_findings(doc)


def after_insert(doc, method=None):
	if is_garage_job(doc):
		sync_active_project(doc)


def on_update(doc, method=None):
	if is_garage_job(doc):
		sync_active_project(doc)


def on_trash(doc, method=None):
	if not is_garage_job(doc):
		return
	refs = submitted_references(doc.name)
	if refs:
		frappe.throw(
			_("This job has submitted documents ({0}); it cannot be deleted.").format(
				", ".join(sorted(set(refs)))
			)
		)
	clear_active_project(doc)


def _clear_stray_stage(doc):
	"""Select fields default to their first option; keep it off ordinary Projects."""
	if doc.get("garage_stage") and not doc.get("garage_vehicle"):
		doc.garage_stage = None


def is_garage_job(doc):
	"""A garage job is a Project with a Garage Vehicle or the Vehicle Repair type."""
	if doc.get("garage_vehicle"):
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


def _validate_findings(doc):
	for row in doc.get("findings") or []:
		if row.result == "Red" and not (row.reading or row.notes or row.finding):
			frappe.throw(_("A red inspection result needs a reading or note."))


def guard_stage(doc, before):
	if before.garage_stage == doc.garage_stage:
		return
	if not in_action():
		frappe.throw(_("Garage stage changes only through job actions."))
	validate_transition(before.garage_stage, doc.garage_stage)


def guard_fields(doc, before):
	fields = STATE_FIELDS + OWNED_FIELDS + IDENTITY_FIELDS + HANDOVER_FIELDS
	changed = [
		field for field in fields if _field_changed(doc, before, field)
	]
	if not changed or in_action():
		return
	frappe.throw(
		_("{0} is managed by garage job actions and cannot be edited directly.").format(
			", ".join(frappe.bold(field) for field in changed)
		)
	)


def _field_changed(doc, before, field):
	old = before.get(field)
	new = doc.get(field)
	if old == new:
		return False
	df = doc.meta.get_field(field)
	if df and df.fieldtype in ("Int", "Float", "Currency", "Percent", "Check"):
		return flt(old) != flt(new)
	if old in (None, "") and new in (None, ""):
		return False
	return True


def guard_closed(doc, before):
	if not before.get("job_closed") or in_action():
		return
	for table in CHILD_TABLES:
		if _rows_signature(before, table) != _rows_signature(doc, table):
			frappe.throw(_("This job is closed. Reopen it before changing work details."))


def _rows_signature(doc, table):
	return [
		{key: value for key, value in row.as_dict().items() if key not in ("idx", "modified", "modified_by")}
		for row in doc.get(table) or []
	]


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


def _settings_project_type():
	return frappe.db.get_single_value("Garage Settings", "project_type") or "Vehicle Repair"
