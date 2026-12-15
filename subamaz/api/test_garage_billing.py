import frappe
from frappe.utils import flt, nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	decline,
	extra_quotation,
	hand_over,
	make_invoice,
	make_quotation,
	make_receipt,
	qc_pass,
	receive_payment,
	release_credit,
	reopen,
	save_work_items,
	send_quotation,
	start_work,
	stop_job,
	waive_fee,
	work_done,
)
from subamaz.testing import SubamazTestCase


class TestGarageBilling(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Billing {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"GB-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.technician = self._employee()
		self._ensure_item()

	def _employee(self):
		name = frappe.db.get_value("Employee", {}, "name")
		if name:
			return name
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "Billing Tech",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": "SubaMaz",
			}
		).insert(ignore_permissions=True).name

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

	def _approved_job(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project

	def _complete(self, project):
		start_work(project, technician=self.technician)
		doc = frappe.get_doc("Project", project)
		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		qc_pass(project)

	def _ready_job(self):
		project = self._approved_job()
		self._complete(project)
		return project

	def _invoice_paid(self, project):
		invoice = frappe.get_doc(
			"Sales Invoice", make_invoice(project)["sales_invoice"]
		)
		invoice.submit()
		receive_payment(
			invoice.name, amount=invoice.outstanding_amount, mode_of_payment="Cash"
		)
		return invoice

	def test_make_invoice_merges_orders(self):
		project = self._approved_job()
		start_work(project, technician=self.technician)
		extra = extra_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 50}]
		)["quotation"]
		send_quotation(extra)
		approve(extra, method="Phone", approved_by_name="Advisor")
		self._complete(project)

		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		self.assertEqual(invoice.docstatus, 0)
		self.assertEqual(invoice.project, project)
		self.assertEqual(invoice.update_stock, 0)
		self.assertEqual(invoice.allocate_advances_automatically, 1)
		self.assertEqual(len(invoice.items), 2)
		self.assertFalse(invoice.taxes)

	def test_make_invoice_requires_ready(self):
		project = self._approved_job()
		start_work(project, technician=self.technician)
		self.assertRaises(frappe.ValidationError, make_invoice, project)

	def test_make_invoice_blocks_undecided_quote(self):
		project = self._approved_job()
		self._complete(project)
		extra_quotation(project, items=[{"item_code": "Labour", "qty": 1, "rate": 50}])
		self.assertRaises(frappe.ValidationError, make_invoice, project)

	def test_handover_blocked_without_invoice(self):
		project = self._ready_job()
		self.assertRaises(
			frappe.ValidationError, hand_over, project, 1300, warranty_days=30
		)

	def test_handover_blocked_with_draft_invoice(self):
		project = self._ready_job()
		make_invoice(project)
		self.assertRaises(
			frappe.ValidationError, hand_over, project, 1300, warranty_days=30
		)

	def test_handover_blocked_unpaid_then_released(self):
		project = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		self.assertRaises(
			frappe.ValidationError, hand_over, project, 1300, warranty_days=30
		)
		release_credit(project, "Trusted customer")
		hand_over(project, 1300, warranty_days=30)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.status, "Completed")
		self.assertEqual(doc.garage_stage, "Delivered")
		self.assertTrue(doc.job_closed)
		self.assertFalse(
			frappe.db.get_value("Garage Vehicle", self.vehicle.name, "active_project")
		)

	def test_full_paid_handover(self):
		project = self._ready_job()
		self._invoice_paid(project)
		hand_over(
			project,
			1400,
			delivered_to="Owner",
			warranty_days=30,
			next_service_date="2026-12-31",
			next_service_km=2000,
		)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.job_outcome, "Repaired")
		self.assertEqual(doc.odometer_out, 1400)
		self.assertEqual(doc.warranty_until, frappe.utils.add_days(frappe.utils.getdate(doc.delivered_on), 30))
		vehicle = frappe.get_doc("Garage Vehicle", self.vehicle.name)
		self.assertEqual(vehicle.current_mileage, 1400)
		self.assertEqual(str(vehicle.next_service_date), "2026-12-31")
		self.assertEqual(vehicle.next_service_km, 2000)

	def test_odometer_out_guard(self):
		project = self._ready_job()
		self._invoice_paid(project)
		self.assertRaises(
			frappe.ValidationError, hand_over, project, 1100, warranty_days=30
		)

	def test_declined_fee_waived_handover(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		decline(quotation, lost_reasons=["Price"])
		waive_fee(project, "Goodwill")
		hand_over(project, 1300, warranty_days=0)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.job_outcome, "Declined")
		self.assertEqual(doc.garage_stage, "Delivered")

	def test_stop_job_invoice_and_handover(self):
		project = self._approved_job()
		stop_job(project, "Customer stopped the work")
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		receive_payment(invoice.name, amount=invoice.outstanding_amount, mode_of_payment="Cash")
		hand_over(project, 1300, warranty_days=0)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.job_outcome, "Stopped")
		self.assertEqual(doc.garage_stage, "Delivered")

	def test_make_receipt_and_duplicate(self):
		project = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		result = receive_payment(
			invoice.name, amount=invoice.outstanding_amount, mode_of_payment="Cash"
		)
		receipt = make_receipt(result["payment_entry"])["receipt"]
		self.assertEqual(frappe.db.get_value("Receipt", receipt, "docstatus"), 1)
		again = make_receipt(result["payment_entry"])
		self.assertEqual(again["receipt"], receipt)

	def test_reopen_manager_only(self):
		project = self._ready_job()
		self._invoice_paid(project)
		hand_over(project, 1400, warranty_days=30)

		user = self._create_user("Garage Service Advisor")
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, reopen, project, "Redo", "In Repair")
		finally:
			frappe.set_user("Administrator")

		reopen(project, "Redo the paint", "In Repair")
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.status, "Open")
		self.assertEqual(doc.garage_stage, "In Repair")
		self.assertFalse(doc.job_closed)

	def _create_user(self, role):
		email = f"test.{frappe.scrub(role)}.billing@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": role,
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)
		return email


	def test_receive_payment_defaults_to_outstanding(self):
		project = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		result = receive_payment(invoice.name, mode_of_payment="Cash")
		pe = frappe.get_doc("Payment Entry", result["payment_entry"])
		self.assertEqual(flt(pe.paid_amount), flt(invoice.outstanding_amount))

	def test_receive_payment_accepts_partial_amount(self):
		project = self._ready_job()
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.submit()
		outstanding = flt(invoice.outstanding_amount)
		amount = flt(outstanding / 2, 2)
		result = receive_payment(
			invoice.name, amount=amount, mode_of_payment="Cash"
		)
		pe = frappe.get_doc("Payment Entry", result["payment_entry"])
		self.assertAlmostEqual(flt(pe.paid_amount), amount, places=2)
		self.assertAlmostEqual(
			flt(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount")),
			outstanding - amount,
			places=2,
		)
