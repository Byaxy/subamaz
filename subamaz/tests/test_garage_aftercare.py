# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import add_days, nowdate

from subamaz.api.garage import _update_vehicle, check_in, make_quotation
from subamaz.garage import reminders
from subamaz.testing import SubamazTestCase


class TestGarageAftercare(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Aftercare {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"AF-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()

	def _completed_job(self, warranty_until):
		return frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Original {frappe.generate_hash(length=6)}",
				"garage_vehicle": self.vehicle.name,
				"customer": self.customer.name,
				"garage_stage": "Delivered",
				"status": "Completed",
				"job_closed": 1,
				"received_on": nowdate(),
				"delivered_on": nowdate(),
				"warranty_until": warranty_until,
			}
		).insert()

	def test_warranty_checkin_creates_claim(self):
		original = self._completed_job(add_days(nowdate(), 30))
		project = check_in(
			self.vehicle.name,
			odometer_in=1300,
			visit_type="Warranty",
			rework_of=original.name,
		)["project"]
		claim = frappe.db.get_value("Project", project, "warranty_claim")
		self.assertTrue(claim)
		doc = frappe.get_doc("Warranty Claim", claim)
		self.assertEqual(doc.garage_vehicle, self.vehicle.name)
		self.assertEqual(doc.garage_originating_project, original.name)
		self.assertEqual(doc.garage_warranty_project, project)

	def test_expired_warranty_needs_manager_override(self):
		original = self._completed_job(add_days(nowdate(), -5))
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"reception.{frappe.generate_hash(length=5)}@example.com",
				"first_name": "Reception",
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": "Garage Reception"}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		try:
			self.assertRaises(
				frappe.PermissionError,
				check_in,
				self.vehicle.name,
				odometer_in=1300,
				visit_type="Warranty",
				rework_of=original.name,
			)
		finally:
			frappe.set_user("Administrator")
		project = check_in(
			self.vehicle.name,
			odometer_in=1300,
			visit_type="Warranty",
			rework_of=original.name,
			warranty_override_reason="Goodwill",
		)["project"]
		self.assertTrue(project)

	def test_warranty_quotation_is_zero_charge(self):
		original = self._completed_job(add_days(nowdate(), 30))
		project = check_in(
			self.vehicle.name,
			odometer_in=1300,
			visit_type="Warranty",
			rework_of=original.name,
		)["project"]
		quotation = make_quotation(
			project,
			items=[{"item_code": "Labour", "qty": 1, "rate": 100}],
			billing_type="Warranty",
		)["quotation"]
		doc = frappe.get_doc("Quotation", quotation)
		self.assertEqual(doc.items[0].discount_percentage, 100)
		self.assertEqual(doc.grand_total, 0)

	def test_vehicle_reminder_is_idempotent(self):
		settings = frappe.get_single("Garage Settings")
		settings.reminder_channel = "Notification Log"
		settings.reminder_lead_days = 30
		settings.reminder_lead_km = 500
		settings.save()
		frappe.db.set_value(
			"Garage Vehicle",
			self.vehicle.name,
			{
				"next_service_date": nowdate(),
				"next_service_km": 1200,
				"current_mileage": 1000,
			},
		)
		reminders.run_daily()
		first = frappe.db.count("Notification Log", {"document_name": self.vehicle.name})
		self.assertEqual(first, 1)
		reminders.run_daily()
		self.assertEqual(
			frappe.db.count("Notification Log", {"document_name": self.vehicle.name}), 1
		)

	def test_handover_clears_reminder_state(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		frappe.db.set_value(
			"Garage Vehicle",
			self.vehicle.name,
			{"last_reminded_service_date": nowdate(), "last_reminded_service_km": 1000},
		)
		doc = frappe.get_doc("Project", project)
		doc.next_service_date = add_days(nowdate(), 180)
		doc.next_service_km = 6000
		_update_vehicle(doc, 1500)
		vehicle = frappe.get_doc("Garage Vehicle", self.vehicle.name)
		self.assertFalse(vehicle.last_reminded_service_date)
		self.assertEqual(vehicle.last_reminded_service_km, 0)
