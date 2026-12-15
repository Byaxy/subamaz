# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import nowdate

from subamaz.api.garage import (
	apply_inspection_template,
	apply_service_template,
	approve,
	check_in,
	new_draft_quotation,
	send_quotation,
	start_work,
)
from subamaz.testing import SubamazTestCase


class TestGarageTemplates(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Templates {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"TP-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.project = check_in(self.vehicle.name, odometer_in=1200)["project"]

	def _service_template(self):
		doc = frappe.get_doc(
			{
				"doctype": "Garage Service Template",
				"template_name": f"Minor Service {frappe.generate_hash(length=5)}",
				"operations": [
					{"item_code": "Labour", "description": "Oil service", "planned_hours": 1}
				],
				"checklist": [{"instruction": "Check tyre pressure", "required": 1}],
			}
		)
		return doc.insert()

	def test_service_template_prepares_draft_quote_tasks_and_checklist(self):
		template = self._service_template()
		result = apply_service_template(self.project, template.name)
		self.assertTrue(result["quotation"])
		self.assertEqual(frappe.db.get_value("Quotation", result["quotation"], "docstatus"), 0)
		self.assertGreaterEqual(result["tasks"], 1)
		self.assertTrue(
			frappe.db.exists("Task", {"project": self.project, "status": "Open"})
		)
		self.assertTrue(
			frappe.db.exists("Garage Finding", {"parent": self.project, "checkpoint": "Check tyre pressure"})
		)

	def test_inspection_template_adds_responses(self):
		template = frappe.get_doc(
			{
				"doctype": "Garage Inspection Template",
				"template_name": f"Safety Check {frappe.generate_hash(length=5)}",
				"items": [
					{
						"checkpoint": "Brake pads",
						"reading_unit": "mm",
						"data_type": "Numeric",
						"recommended_item": "Labour",
					}
				],
			}
		).insert()
		result = apply_inspection_template(self.project, template.name)
		self.assertEqual(result["findings"], 1)
		row = frappe.get_all(
			"Garage Finding",
			filters={"parent": self.project, "checkpoint": "Brake pads"},
			fields=["name", "result"],
		)[0]
		self.assertEqual(row.result, "Pending")

	def test_red_result_requires_reading_or_note(self):
		project = frappe.get_doc("Project", self.project)
		project.append("findings", {"checkpoint": "Brakes", "result": "Red"})
		self.assertRaises(frappe.ValidationError, project.save)
		project.reload()
		project.append(
			"findings", {"checkpoint": "Brakes", "result": "Red", "reading": "1mm"}
		)
		project.save()

	def test_findings_can_be_proposed_to_draft_quotation(self):
		project = frappe.get_doc("Project", self.project)
		project.append(
			"findings",
			{"checkpoint": "Brake pads", "result": "Red", "reading": "1mm", "recommended_item": "Labour"},
		)
		project.save()
		finding = frappe.get_all(
			"Garage Finding", filters={"parent": self.project}, pluck="name", limit_page_length=1
		)[0]
		quotation = new_draft_quotation(self.project)["quotation"]
		from subamaz.api.garage import add_findings_to_quotation

		result = add_findings_to_quotation(self.project, quotation, [finding])
		self.assertEqual(result["items"], 1)
		item = frappe.get_doc("Quotation", quotation).items[0]
		self.assertEqual(item.garage_source_finding, finding)


	def test_template_applies_to_existing_draft_idempotently(self):
		template = self._service_template()
		draft = new_draft_quotation(self.project)["quotation"]
		first = apply_service_template(self.project, template.name)
		self.assertEqual(first["quotation"], draft)
		self.assertGreater(first["items"], 0)
		item_count = len(frappe.get_doc("Quotation", draft).items)
		second = apply_service_template(self.project, template.name)
		self.assertEqual(second["items"], 0)
		self.assertEqual(second["tasks"], 0)
		self.assertEqual(second["findings"], 0)
		self.assertEqual(len(frappe.get_doc("Quotation", draft).items), item_count)


	def test_template_tasks_reconcile_with_so_lines(self):
		template = self._service_template()
		result = apply_service_template(self.project, template.name)
		send_quotation(result["quotation"])
		approve(result["quotation"], method="Phone", approved_by_name="Advisor")
		start_work(self.project)
		tasks = frappe.get_all(
			"Task",
			filters={"project": self.project, "garage_task": 1},
			fields=["name", "garage_sales_order_item", "garage_template_item"],
		)
		self.assertEqual(len(tasks), 1)
		self.assertTrue(tasks[0].garage_sales_order_item)
		self.assertTrue(tasks[0].garage_template_item)
