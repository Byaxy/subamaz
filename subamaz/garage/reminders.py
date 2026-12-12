import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, nowdate

from subamaz.garage import deferred

CHANNELS = ("Notification Log", "ToDo", "Email")


def run_daily():
	settings = frappe.get_single("Garage Settings")
	_remind_vehicles(settings)
	_remind_deferred(settings)


def _remind_vehicles(settings):
	lead_days = cint(settings.reminder_lead_days)
	lead_km = cint(settings.reminder_lead_km)
	vehicles = frappe.get_all(
		"Garage Vehicle",
		filters={"customer": ["!=", ""]},
		fields=[
			"name",
			"customer",
			"current_mileage",
			"next_service_date",
			"next_service_km",
			"last_reminded_service_date",
			"last_reminded_service_km",
		],
	)
	for vehicle in vehicles:
		if not (vehicle.next_service_date or vehicle.next_service_km):
			continue
		if not _due(vehicle, lead_days, lead_km):
			continue
		if _already_reminded(vehicle):
			continue
		_create_reminder(
			settings,
			subject=_("Service due for {0}").format(vehicle.name),
			body=_(
				"Vehicle {0} is due for service (date {1}, km {2})."
			).format(vehicle.name, vehicle.next_service_date or "-", vehicle.next_service_km or "-"),
			reference_type="Garage Vehicle",
			reference_name=vehicle.name,
			customer=vehicle.customer,
		)
		_mark_vehicle(vehicle)


def _remind_deferred(settings):
	for item in deferred.due():
		if item.last_contact_on and getdate(item.last_contact_on) >= getdate(item.follow_up_date):
			continue
		_create_reminder(
			settings,
			subject=_("Deferred repair follow-up: {0}").format(item.name),
			body=_("Follow up on deferred repair for vehicle {0}.").format(item.garage_vehicle),
			reference_type="Garage Deferred Repair",
			reference_name=item.name,
			customer=item.customer,
		)
		frappe.db.set_value(
			"Garage Deferred Repair", item.name, "last_contact_on", now_datetime()
		)


def _due(vehicle, lead_days, lead_km):
	date_due = bool(vehicle.next_service_date) and getdate(
		vehicle.next_service_date
	) <= getdate(add_days(nowdate(), lead_days))
	km_due = bool(vehicle.next_service_km) and cint(vehicle.current_mileage) >= (
		cint(vehicle.next_service_km) - lead_km
	)
	return date_due or km_due


def _already_reminded(vehicle):
	date_done = (
		vehicle.next_service_date
		and vehicle.last_reminded_service_date
		and getdate(vehicle.next_service_date) == getdate(vehicle.last_reminded_service_date)
	)
	km_done = (
		vehicle.next_service_km
		and vehicle.last_reminded_service_km
		and cint(vehicle.next_service_km) == cint(vehicle.last_reminded_service_km)
	)
	if vehicle.next_service_date and vehicle.next_service_km:
		return bool(date_done and km_done)
	if vehicle.next_service_date:
		return bool(date_done)
	return bool(km_done)


def _mark_vehicle(vehicle):
	frappe.db.set_value(
		"Garage Vehicle",
		vehicle.name,
		{
			"last_reminded_service_date": vehicle.next_service_date,
			"last_reminded_service_km": cint(vehicle.next_service_km),
			"last_contact_on": now_datetime(),
		},
		update_modified=False,
	)


def _create_reminder(settings, subject, body, reference_type, reference_name, customer):
	channel = settings.reminder_channel or "Notification Log"
	if channel == "Email":
		email = frappe.db.get_value("Customer", customer, "email_id")
		if email:
			frappe.sendmail(recipients=[email], subject=subject, message=body)
			return
		channel = "Notification Log"
	if channel == "ToDo":
		frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": body,
				"allocated_to": _owner(),
				"date": nowdate(),
				"reference_type": reference_type,
				"reference_name": reference_name,
				"status": "Open",
			}
		).insert(ignore_permissions=True)
		return
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"subject": subject,
			"for_user": _owner(),
			"type": "Alert",
			"document_type": reference_type,
			"document_name": reference_name,
			"email_content": body,
		}
	).insert(ignore_permissions=True)


def _owner():
	users = frappe.get_all(
		"Has Role",
		filters={"role": "Garage Service Advisor", "parenttype": "User"},
		pluck="parent",
		limit_page_length=1,
	)
	return users[0] if users else "Administrator"
