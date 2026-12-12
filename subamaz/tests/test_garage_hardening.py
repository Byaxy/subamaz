# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	get_job_actions,
	hand_over,
	make_invoice,
	make_quotation,
	make_receipt,
	qc_pass,
	receive_payment,
	release_credit,
	save_checkup,
	save_work_items,
	send_quotation,
	start_work,
	work_done,
)
from subamaz.testing import SubamazTestCase


class TestGarageHardening(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.company = "SubaMaz"
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Hardening {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"HX-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self._ensure_item()

	def _ensure_item(self):
		if frappe.db.exists("Item", "Labour"):
			return
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": "Labour",
				"item_name": "Labour",
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)

	def _user(self, role):
		suffix = frappe.generate_hash(length=6)
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": f"hx.{frappe.scrub(role)}.{suffix}@example.com",
				"first_name": role,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)

	def _employee(self, user=None):
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": self.company,
				"user_id": user,
			}
		).insert(ignore_permissions=True).name

	def _approved_job(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project

	def _ready_job(self):
		project = self._approved_job()
		technician = self._employee()
		start_work(project, technician=technician)
		doc = frappe.get_doc("Project", project)
		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		qc_pass(project)
		return project, technician

	def _direct_invoice(self, project, rate=50):
		currency = frappe.db.get_value("Company", self.company, "default_currency")
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = self.company
		invoice.customer = self.customer.name
		invoice.project = project
		invoice.posting_date = nowdate()
		invoice.currency = currency
		invoice.conversion_rate = 1
		invoice.price_list_currency = currency
		invoice.plc_conversion_rate = 1
		invoice.append("items", {"item_code": "Labour", "qty": 1, "rate": rate})
		invoice.insert()
		invoice.submit()
		return invoice

	def test_action_manifest_is_role_scoped(self):
		project = self._approved_job()
		tech_user = self._user("Garage Technician")
		technician = self._employee(tech_user.name)
		start_work(project, technician=technician)

		frappe.set_user(tech_user.name)
		try:
			actions = {row["name"]: row for row in get_job_actions(project)}
		finally:
			frappe.set_user("Administrator")

		visible = {name for name, row in actions.items() if row["visible"]}
		self.assertIn("save_work_items", visible)
		self.assertNotIn("make_invoice", visible)
		self.assertNotIn("stop_job", visible)
		self.assertNotIn("release_credit", visible)

		manager = self._user("Garage Manager")
		frappe.set_user(manager.name)
		try:
			manager_actions = {row["name"]: row for row in get_job_actions(project)}
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(manager_actions["stop_job"]["visible"])

	def test_handover_action_matches_readiness(self):
		project, _technician = self._ready_job()
		make_invoice(project)
		actions = {row["name"]: row for row in get_job_actions(project)}
		# Draft invoice blocks handover and the manifest says why.
		self.assertFalse(actions["hand_over"]["enabled"])
		self.assertTrue(actions["hand_over"]["blocking_reason"])

	def test_technician_can_only_touch_assigned_work(self):
		project = self._approved_job()
		tech_user = self._user("Garage Technician")
		technician = self._employee(tech_user.name)
		start_work(project, technician=technician)
		doc = frappe.get_doc("Project", project)
		rows = [{"name": row.name, "done": 1} for row in doc.work_items]

		frappe.set_user(tech_user.name)
		try:
			save_work_items(project, work_items=rows)
			other = self._employee()
			frappe.db.set_value("Project", project, "technician", other)
			self.assertRaises(
				frappe.PermissionError, save_work_items, project, work_items=rows
			)
		finally:
			frappe.set_user("Administrator")

	def test_inspector_can_save_checkup_technician_cannot(self):
		project = self._approved_job()
		inspector = self._user("Garage Inspector")
		frappe.set_user(inspector.name)
		try:
			save_checkup(project, {"diagnosis_summary": "Brake pads worn"})
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Project", project, "diagnosis_summary"),
			"Brake pads worn",
		)

		tech_user = self._user("Garage Technician")
		frappe.set_user(tech_user.name)
		try:
			self.assertRaises(
				frappe.PermissionError,
				save_checkup,
				project,
				{"diagnosis_summary": "Nope"},
			)
		finally:
			frappe.set_user("Administrator")

	def test_quotation_and_approval_retries_are_idempotent(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		items = [{"item_code": "Labour", "qty": 1, "rate": 100}]
		first = make_quotation(project, items=items)["quotation"]
		second = make_quotation(project, items=items)["quotation"]
		self.assertEqual(first, second)
		send_quotation(first)
		order = approve(first, method="Phone", approved_by_name="Advisor")["sales_order"]
		again = approve(first, method="Phone", approved_by_name="Advisor")["sales_order"]
		self.assertEqual(order, again)

	def test_invoice_retry_returns_same_draft(self):
		project, _technician = self._ready_job()
		first = make_invoice(project)["sales_invoice"]
		second = make_invoice(project)["sales_invoice"]
		self.assertEqual(first, second)

	def test_credit_release_is_scoped_and_new_balance_needs_new_release(self):
		project, _technician = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()

		release_credit(project, "Trusted customer")
		doc = frappe.get_doc("Project", project)
		self.assertTrue(doc.garage_credit_releases)
		self.assertTrue(all(row.approved_outstanding_amount > 0 for row in doc.garage_credit_releases))

		self._direct_invoice(project, rate=75)
		self.assertRaises(
			frappe.ValidationError, hand_over, project, 1300, warranty_days=30
		)
		release_credit(project, "Cover the new invoice")
		hand_over(project, 1300, warranty_days=30)
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Delivered"
		)

	def test_receipt_mirrors_payment_entry_and_pe_is_locked(self):
		project, _technician = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		payment = receive_payment(
			invoice.name, amount=invoice.outstanding_amount, mode_of_payment="Cash"
		)["payment_entry"]
		receipt_name = make_receipt(payment)["receipt"]
		receipt = frappe.get_doc("Receipt", receipt_name)
		self.assertEqual(receipt.total_amount_received, frappe.get_doc("Payment Entry", payment).paid_amount)

		pe = frappe.get_doc("Payment Entry", payment)
		pe.reference_no = "CHANGED"
		self.assertRaises(frappe.ValidationError, pe.save)

		frappe.db.savepoint("before_pe_cancel")
		self.assertRaises(frappe.ValidationError, pe.cancel)
		frappe.db.rollback(save_point="before_pe_cancel")

		receipt.reload()
		receipt.cancel()
		pe.reload()
		pe.cancel()
