# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import flt, nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	make_invoice,
	make_quotation,
	qc_pass,
	save_work_items,
	send_quotation,
	start_work,
	work_done,
)
from subamaz.testing import SubamazTestCase

COMPANY = "SubaMaz"
TEMPLATE = "Uganda Tax - SM"


class TestGarageTax(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Tax {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"TX-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.employee = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Tax Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": COMPANY,
			}
		).insert(ignore_permissions=True).name

	def _settings(self, policy, template=None):
		settings = frappe.get_single("Garage Settings")
		settings.tax_policy = policy
		settings.garage_tax_template = template
		settings.save()

	def _approved_job(self, row=None):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		item = {"item_code": "Labour", "qty": 1, "rate": 100}
		item.update(row or {})
		quotation = make_quotation(project, items=[item])["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project, quotation

	def _ready(self, project):
		start_work(project, technician=self.employee)
		doc = frappe.get_doc("Project", project)
		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		qc_pass(project)

	def test_no_tax_policy_keeps_zero_tax(self):
		self._settings("No Tax")
		_project, quotation = self._approved_job()
		quote = frappe.get_doc("Quotation", quotation)
		self.assertFalse(quote.taxes)
		self.assertEqual(flt(quote.total_taxes_and_charges), 0)

	def test_template_flows_quotation_to_invoice(self):
		self._settings("Template", TEMPLATE)
		project, quotation = self._approved_job()
		quote = frappe.get_doc("Quotation", quotation)
		self.assertTrue(quote.taxes)
		self.assertGreater(flt(quote.total_taxes_and_charges), 0)

		order = frappe.get_doc(
			"Sales Order",
			frappe.db.get_value("Sales Order Item", {"prevdoc_docname": quotation}, "parent"),
		)
		self.assertTrue(order.taxes)
		self.assertGreater(flt(order.total_taxes_and_charges), 0)

		self._ready(project)
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		self.assertTrue(invoice.taxes)
		self.assertGreater(flt(invoice.grand_total), flt(invoice.net_total))

	def test_item_details_survive_mapping(self):
		self._settings("No Tax")
		_project, quotation = self._approved_job(
			{"description": "Custom labour line"}
		)
		quote_item = frappe.get_doc("Quotation", quotation).items[0]
		self.assertEqual(quote_item.description, "Custom labour line")
		order = frappe.get_doc(
			"Sales Order",
			frappe.db.get_value("Sales Order Item", {"prevdoc_docname": quotation}, "parent"),
		)
		self.assertEqual(order.items[0].description, "Custom labour line")
