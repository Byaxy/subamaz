# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	get_job_actions,
	make_invoice,
	make_quotation,
	new_draft_quotation,
	send_quotation,
	start_work,
)
from subamaz.testing import SubamazTestCase


class TestGarageActions(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Actions {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"AC-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.employee = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Action Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": "SubaMaz",
			}
		).insert(ignore_permissions=True).name

	def _job(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project

	def test_manifest_includes_stock_and_labour_actions(self):
		project = self._job()
		start_work(project, technician=self.employee)
		actions = {row["name"]: row for row in get_job_actions(project)}
		for name in ("request_parts", "issue_parts", "return_parts", "log_time"):
			self.assertIn(name, actions)
			self.assertTrue(actions[name]["visible"])

	def test_manifest_blocks_handover_with_draft_invoice(self):
		project = self._job()
		start_work(project, technician=self.employee)
		doc = frappe.get_doc("Project", project)
		from subamaz.api.garage import qc_pass, save_work_items, work_done

		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		qc_pass(project)
		make_invoice(project)
		actions = {row["name"]: row for row in get_job_actions(project)}
		self.assertFalse(actions["hand_over"]["enabled"])
		self.assertTrue(actions["hand_over"]["blocking_reason"])


	def test_manifest_includes_template_and_findings_actions(self):
		frappe.get_doc(
			{
				"doctype": "Garage Service Template",
				"template_name": f"Action Service {frappe.generate_hash(length=5)}",
				"active": 1,
				"operations": [{"item_code": "Labour", "description": "Service"}],
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Garage Inspection Template",
				"template_name": f"Action Inspection {frappe.generate_hash(length=5)}",
				"active": 1,
				"items": [{"checkpoint": "Tyres", "data_type": "Text"}],
			}
		).insert()
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		doc = frappe.get_doc("Project", project)
		doc.append("findings", {"checkpoint": "Tyres", "result": "Pending"})
		doc.save()
		new_draft_quotation(project)
		actions = {row["name"]: row for row in get_job_actions(project)}
		self.assertIn("open_draft_quotation", actions)
		self.assertNotIn("make_quotation", actions)
		for name in (
			"apply_service_template",
			"apply_inspection_template",
			"add_findings_to_quotation",
		):
			self.assertIn(name, actions)
			self.assertTrue(actions[name]["visible"])
