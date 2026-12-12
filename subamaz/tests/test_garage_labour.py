# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import flt, nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	log_time,
	make_quotation,
	send_quotation,
	start_work,
	submit_timesheet,
)
from subamaz.testing import SubamazTestCase

COMPANY = "SubaMaz"


class TestGarageLabour(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Labour {suffix}"}
		).insert()
		self.vehicle = self._vehicle(suffix)
		self.employee = self._employee()

	def _vehicle(self, suffix):
		return frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"LB-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()

	def _employee(self):
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Labour Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": COMPANY,
			}
		).insert(ignore_permissions=True).name

	def _approved_job(self, vehicle=None):
		vehicle = vehicle or self.vehicle
		project = check_in(vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project

	def _activity_cost(self):
		if frappe.db.exists(
			"Activity Cost",
			{"employee": self.employee, "activity_type": "Garage Labour"},
		):
			return
		frappe.get_doc(
			{
				"doctype": "Activity Cost",
				"employee": self.employee,
				"activity_type": "Garage Labour",
				"costing_rate": 50,
				"billing_rate": 100,
			}
		).insert(ignore_permissions=True)

	def test_start_work_creates_linked_task(self):
		project = self._approved_job()
		start_work(project, technician=self.employee)
		task = frappe.db.get_value(
			"Task", {"project": project, "garage_sales_order_item": ["!=", ""]}, "name"
		)
		self.assertTrue(task)
		work_item = frappe.db.get_value(
			"Garage Work Item", {"parent": project, "kind": "Labour"}, "name"
		)
		self.assertEqual(frappe.db.get_value("Garage Work Item", work_item, "task"), task)

	def test_timesheet_is_cost_only(self):
		project = self._approved_job()
		start_work(project, technician=self.employee)
		task = frappe.db.get_value("Task", {"project": project}, "name")
		self._activity_cost()

		invoices_before = frappe.db.count("Sales Invoice", {"project": project})
		name = log_time(project, task, employee=self.employee, hours=2)["timesheet"]
		submit_timesheet(name)

		timesheet = frappe.get_doc("Timesheet", name)
		self.assertEqual(timesheet.docstatus, 1)
		self.assertEqual(timesheet.time_logs[0].is_billable, 0)
		self.assertGreater(flt(timesheet.time_logs[0].costing_amount), 0)
		self.assertEqual(
			frappe.db.count("Sales Invoice", {"project": project}), invoices_before
		)
		project_doc = frappe.get_doc("Project", project)
		self.assertGreater(flt(project_doc.total_costing_amount), 0)

	def test_shared_invoice_allocates_by_item_project(self):
		second_vehicle = self._vehicle(frappe.generate_hash(length=5))
		project_a = self._approved_job()
		project_b = self._approved_job(second_vehicle)
		currency = frappe.db.get_value("Company", COMPANY, "default_currency")
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = COMPANY
		invoice.customer = self.customer.name
		invoice.posting_date = nowdate()
		invoice.currency = currency
		invoice.conversion_rate = 1
		invoice.price_list_currency = currency
		invoice.plc_conversion_rate = 1
		invoice.append(
			"items", {"item_code": "Labour", "qty": 1, "rate": 100, "project": project_a}
		)
		invoice.append(
			"items", {"item_code": "Labour", "qty": 1, "rate": 300, "project": project_b}
		)
		invoice.insert()
		invoice.submit()

		a = frappe.get_doc("Project", project_a)
		b = frappe.get_doc("Project", project_b)
		self.assertAlmostEqual(flt(a.total_outstanding_amount), 100, places=2)
		self.assertAlmostEqual(flt(b.total_outstanding_amount), 300, places=2)
