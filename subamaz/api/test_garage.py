import frappe
from frappe.utils import now_datetime

from subamaz.api.garage import (
	approve,
	cancel_checkin,
	check_in,
	checkup_fee_invoice,
	decline,
	get_item_rate,
	make_quotation,
	new_draft_quotation,
	receive_deposit,
	send_quotation,
	start_checkup,
)
from subamaz.testing import SubamazTestCase


class TestGarageFlow(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.company = "SubaMaz"
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Flow {suffix}"}
		).insert()
		self.vehicle = self._make_vehicle(suffix, mileage=1000)
		self._ensure_item()

	def _make_vehicle(self, suffix, mileage=0):
		return frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"GF-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": mileage,
			}
		).insert()

	def _ensure_item(self):
		if not frappe.db.exists("Item", "Labour"):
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

	def _make_priced_item(self):
		suffix = frappe.generate_hash(length=6)
		code = f"_Test Garage Rate {suffix}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": "Garage Rate Item",
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		).insert()
		price_list = f"_Test Garage Selling {suffix}"
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": price_list,
				"selling": 1,
				"currency": "UGX",
				"enabled": 1,
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": code,
				"price_list": price_list,
				"price_list_rate": 77777,
				"uom": "Nos",
				"currency": "UGX",
				"selling": 1,
			}
		).insert()
		self.customer.default_price_list = price_list
		self.customer.save()
		return code, price_list

	def _check_in(self, vehicle=None):
		return check_in(
			(vehicle or self.vehicle).name,
			odometer_in=1200,
			fuel_level="1/2",
			customer_complaint="Noise from the engine",
		)["project"]

	def _quote(self, project=None):
		project = project or self._check_in()
		quotation = make_quotation(
			project,
			items=[{"item_code": "Labour", "qty": 1, "rate": 100}],
			billing_type="Repair",
		)["quotation"]
		send_quotation(quotation)
		return project, quotation

	def test_get_item_rate_from_customer_price_list(self):
		code, price_list = self._make_priced_item()
		project = self._check_in()
		result = get_item_rate(code, project)
		self.assertEqual(result["rate"], 77777)
		self.assertEqual(result["price_list_rate"], 77777)
		self.assertEqual(result["selling_price_list"], price_list)

	def test_make_quotation_autofills_rate(self):
		code, price_list = self._make_priced_item()
		project = self._check_in()
		quotation = frappe.get_doc(
			"Quotation",
			make_quotation(project, items=[{"item_code": code, "qty": 1}])["quotation"],
		)
		self.assertEqual(quotation.selling_price_list, price_list)
		self.assertEqual(quotation.items[0].rate, 77777)
		self.assertEqual(quotation.items[0].price_list_rate, 77777)

	def test_make_quotation_keeps_explicit_rate(self):
		code, _price_list = self._make_priced_item()
		project = self._check_in()
		quotation = frappe.get_doc(
			"Quotation",
			make_quotation(
				project, items=[{"item_code": code, "qty": 1, "rate": 12345}]
			)["quotation"],
		)
		self.assertEqual(quotation.items[0].rate, 12345)
		self.assertEqual(quotation.items[0].price_list_rate, 77777)

	def test_check_in_creates_project(self):
		project = frappe.get_doc("Project", self._check_in())
		self.assertEqual(project.garage_stage, "Received")
		self.assertEqual(project.garage_vehicle, self.vehicle.name)
		self.assertIn(self.vehicle.name, project.project_name)
		self.assertEqual(
			frappe.db.get_value("Garage Vehicle", self.vehicle.name, "active_project"),
			project.name,
		)

	def test_check_in_retry_returns_same_open_job(self):
		first = self._check_in()
		second = self._check_in()
		self.assertEqual(first, second)

	def test_check_in_blocks_a_different_second_job(self):
		self._check_in()
		self.assertRaises(
			frappe.ValidationError,
			check_in,
			self.vehicle.name,
			odometer_in=1300,
			customer_complaint="Different complaint",
		)

	def test_odometer_guard_for_non_manager(self):
		vehicle = self._make_vehicle(frappe.generate_hash(length=5), mileage=5000)
		user = self._create_user("Garage Reception")
		frappe.set_user(user)
		try:
			self.assertRaises(
				frappe.ValidationError,
				check_in,
				vehicle.name,
				odometer_in=4000,
			)
		finally:
			frappe.set_user("Administrator")

	def test_make_quotation_sets_project_and_stage(self):
		project_id = self._check_in()
		quotation = frappe.get_doc(
			"Quotation",
			make_quotation(
				project_id,
				items=[{"item_code": "Labour", "qty": 1, "rate": 100}],
				billing_type="Repair",
			)["quotation"],
		)
		self.assertEqual(quotation.project, project_id)
		self.assertEqual(quotation.garage_vehicle, self.vehicle.name)
		self.assertEqual(quotation.garage_billing_type, "Repair")
		self.assertEqual(quotation.docstatus, 0)
		project = frappe.get_doc("Project", project_id)
		self.assertEqual(project.garage_stage, "Received")
		quotation.submit()
		project.reload()
		self.assertEqual(project.garage_stage, "Quoted")

	def test_start_checkup(self):
		project = self._check_in()
		start_checkup(project)
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "Check-up")

	def test_send_quotation_submits(self):
		_project, quotation = self._quote()
		self.assertEqual(frappe.db.get_value("Quotation", quotation, "docstatus"), 1)

	def test_approve_creates_sales_order(self):
		project, quotation = self._quote()
		result = approve(
			quotation,
			method="WhatsApp",
			approved_by_name="John Doe",
			approved_on=now_datetime(),
		)
		order = frappe.get_doc("Sales Order", result["sales_order"])
		self.assertEqual(order.docstatus, 1)
		self.assertEqual(order.skip_delivery_note, 1)
		self.assertEqual(order.project, project)
		self.assertEqual(order.garage_vehicle, self.vehicle.name)
		self.assertEqual(order.garage_billing_type, "Repair")
		self.assertFalse(order.taxes)
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "Approved")

	def test_approve_requires_consent(self):
		_project, quotation = self._quote()
		self.assertRaises(frappe.ValidationError, approve, quotation)

	def test_decline_marks_lost_and_stage(self):
		project, quotation = self._quote()
		decline(quotation, lost_reasons=["Price"], detailed_reason="Too expensive")
		self.assertEqual(frappe.db.get_value("Quotation", quotation, "status"), "Lost")
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "Declined")

	def test_checkup_fee_invoice_draft(self):
		project, quotation = self._quote()
		decline(quotation, lost_reasons=["Price"])
		invoice = frappe.get_doc(
			"Sales Invoice", checkup_fee_invoice(project, rate=50)["sales_invoice"]
		)
		self.assertEqual(invoice.docstatus, 0)
		self.assertEqual(invoice.garage_billing_type, "Check-up Fee")
		self.assertEqual(invoice.is_checkup_fee, 1)
		self.assertEqual(invoice.project, project)
		self.assertFalse(invoice.update_stock)

	def test_deposit_creates_payment_and_receipt(self):
		_project, quotation = self._quote()
		order = approve(
			quotation, method="Phone", approved_by_name="Jane", approved_on=now_datetime()
		)["sales_order"]
		result = receive_deposit(order, amount=50, mode_of_payment="Cash")
		payment = frappe.get_doc("Payment Entry", result["payment_entry"])
		self.assertEqual(payment.docstatus, 1)
		self.assertEqual(payment.payment_type, "Receive")
		self.assertEqual(payment.project, _project)
		receipt = frappe.get_doc("Receipt", result["receipt"])
		self.assertEqual(receipt.docstatus, 1)
		self.assertEqual(payment.name, frappe.db.get_value("Receipt Payment", {"parent": receipt.name}, "payment_entry"))
		self.assertEqual(
			frappe.db.get_value("Payment Entry", payment.name, "custom_receipt"), receipt.name
		)

	def test_cancel_checkin_allowed_then_blocked(self):
		project = self._check_in()
		cancel_checkin(project)
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "Cancelled")
		self.assertEqual(frappe.db.get_value("Project", project, "status"), "Cancelled")

		self.vehicle = self._make_vehicle(frappe.generate_hash(length=5), mileage=100)
		project2, _quotation = self._quote(self._check_in())
		self.assertRaises(frappe.ValidationError, cancel_checkin, project2)

	def _create_user(self, role):
		email = f"test.{frappe.scrub(role)}.flow@example.com"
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


	def test_new_draft_quotation_is_reused(self):
		project = self._check_in()
		first = new_draft_quotation(project)["quotation"]
		second = new_draft_quotation(project)["quotation"]
		self.assertEqual(first, second)

	def test_conflicting_draft_quotation_is_rejected(self):
		project = self._check_in()
		make_quotation(project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}])
		self.assertRaises(
			frappe.ValidationError,
			make_quotation,
			project,
			items=[{"item_code": "Labour", "qty": 2, "rate": 200}],
		)

	def test_native_submit_sets_quoted_stage(self):
		project = self._check_in()
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Received"
		)
		frappe.get_doc("Quotation", quotation).submit()
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Quoted"
		)

	def test_cancelling_last_quotation_reverts_stage(self):
		project = self._check_in()
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		frappe.get_doc("Quotation", quotation).cancel()
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Received"
		)

	def test_cancelling_quotation_returns_to_checkup_when_evidence_exists(self):
		project = self._check_in()
		start_checkup(project)
		frappe.db.set_value("Project", project, "test_drive_done", 1)
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		frappe.get_doc("Quotation", quotation).cancel()
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Check-up"
		)
