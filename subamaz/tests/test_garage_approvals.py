# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import add_days, nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	make_quotation,
	new_draft_quotation,
	record_line_decisions,
	send_quotation,
	start_work,
)
from subamaz.testing import SubamazTestCase


class TestGarageApprovals(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Approvals {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"AP-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.employee = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Approval Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": "SubaMaz",
			}
		).insert(ignore_permissions=True).name

	def _quotation(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project,
			items=[
				{"item_code": "Labour", "qty": 1, "rate": 100},
				{"item_code": "Labour", "qty": 1, "rate": 50},
			],
		)["quotation"]
		send_quotation(quotation)
		return project, quotation

	def test_mixed_approval_maps_only_approved_lines(self):
		_project, quotation = self._quotation()
		doc = frappe.get_doc("Quotation", quotation)
		first, second = doc.items[0], doc.items[1]
		record_line_decisions(
			quotation,
			[
				{"name": first.name, "status": "Approved", "qty": 1},
				{"name": second.name, "status": "Declined"},
			],
		)
		order = approve(quotation, method="Phone", approved_by_name="Advisor")["sales_order"]
		items = frappe.get_doc("Sales Order", order).items
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0].rate, 100)
		self.assertEqual(frappe.db.get_value("Quotation Item", second.name, "garage_approval_status"), "Declined")

	def test_whole_quotation_approval_keeps_simple_journey(self):
		_project, quotation = self._quotation()
		order = approve(quotation, method="Phone", approved_by_name="Advisor")["sales_order"]
		self.assertEqual(len(frappe.get_doc("Sales Order", order).items), 2)

	def test_deferred_line_creates_queue_record(self):
		_project, quotation = self._quotation()
		doc = frappe.get_doc("Quotation", quotation)
		record_line_decisions(
			quotation,
			[
				{"name": doc.items[0].name, "status": "Approved", "qty": 1},
				{
					"name": doc.items[1].name,
					"status": "Deferred",
					"deferred_until": add_days(nowdate(), 60),
				},
			],
		)
		deferred = frappe.get_all(
			"Garage Deferred Repair",
			filters={"quotation": quotation, "status": "Open"},
			fields=["name", "quotation_item"],
		)
		self.assertEqual(len(deferred), 1)
		self.assertEqual(deferred[0].quotation_item, doc.items[1].name)

	def test_pending_extra_line_blocks_start_work(self):
		project, quotation = self._quotation()
		approve(quotation, method="Phone", approved_by_name="Advisor")
		new_draft_quotation(project, "Extra Work")
		self.assertRaises(
			frappe.ValidationError, start_work, project, technician=self.employee
		)
