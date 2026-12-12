from unittest import mock

import frappe
from frappe.utils import add_days, nowdate

from subamaz.api.backfill import (
	assign_documents,
	build_preview,
	commit,
	preview,
	sync_vehicle_history,
)
from subamaz.testing import SubamazTestCase


class TestBackfill(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.company = "SubaMaz"
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Backfill {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"BF-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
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

	def _currency(self):
		return frappe.db.get_value("Company", self.company, "default_currency")

	def _make_sales_order(self, vehicle=True):
		order = frappe.new_doc("Sales Order")
		order.company = self.company
		order.customer = self.customer.name
		order.transaction_date = nowdate()
		order.delivery_date = add_days(nowdate(), 7)
		order.currency = self._currency()
		order.conversion_rate = 1
		order.price_list_currency = order.currency
		order.plc_conversion_rate = 1
		if vehicle:
			order.garage_vehicle = self.vehicle.name
		order.append(
			"items",
			{"item_code": "Labour", "qty": 1, "rate": 100, "delivery_date": order.delivery_date},
		)
		order.insert()
		order.submit()
		return order

	def _make_invoice_from_order(self, order):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		invoice = make_sales_invoice(order.name)
		invoice.update_stock = 0
		invoice.insert()
		invoice.submit()
		return invoice

	def _make_direct_invoice(self, vehicle=True):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = self.company
		invoice.customer = self.customer.name
		invoice.posting_date = nowdate()
		invoice.currency = self._currency()
		invoice.conversion_rate = 1
		invoice.price_list_currency = invoice.currency
		invoice.plc_conversion_rate = 1
		if vehicle:
			invoice.garage_vehicle = self.vehicle.name
		invoice.append("items", {"item_code": "Labour", "qty": 1, "rate": 150})
		invoice.insert()
		invoice.submit()
		return invoice

	def _make_payment(self, invoice):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		payment = get_payment_entry(
			"Sales Invoice",
			invoice.name,
			party_amount=invoice.outstanding_amount,
			bank_account="Cash - SM",
		)
		payment.mode_of_payment = "Cash"
		payment.insert()
		payment.submit()
		return payment

	def _make_project(self, customer=None, vehicle=None):
		suffix = frappe.generate_hash(length=6)
		return frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Backfill Job {suffix}",
				"garage_vehicle": vehicle or self.vehicle.name,
				"customer": customer or self.customer.name,
				"garage_stage": "Approved",
				"received_on": nowdate(),
			}
		).insert()

	def _preview(self, **filters):
		return build_preview({"garage_vehicle": self.vehicle.name, **filters})

	def _create_user(self, role=None):
		suffix = frappe.generate_hash(length=5)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"backfill.{suffix}@example.com",
				"first_name": "Backfill",
				"send_welcome_email": 0,
				"user_type": "System User" if role else "Website User",
				"roles": [{"role": role}] if role else [],
			}
		)
		return user.insert(ignore_permissions=True).name

	def test_guest_cannot_preview_or_sync(self):
		frappe.set_user("Guest")
		try:
			self.assertRaises(frappe.PermissionError, preview, "{}")
			self.assertRaises(
				frappe.PermissionError, sync_vehicle_history, self.vehicle.name
			)
		finally:
			frappe.set_user("Administrator")

	def test_roleless_user_cannot_preview(self):
		user = self._create_user()
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, preview, "{}")
		finally:
			frappe.set_user("Administrator")

	def test_operational_roles_cannot_preview_or_commit(self):
		for role in (
			"Garage Reception",
			"Garage Technician",
			"Garage Inspector",
			"Garage Supervisor",
		):
			user = self._create_user(role)
			frappe.set_user(user)
			try:
				self.assertRaises(frappe.PermissionError, preview, "{}")
				self.assertRaises(frappe.PermissionError, commit, "{}")
			finally:
				frappe.set_user("Administrator")

	def test_manager_preview_returns_only_wizard_fields(self):
		order = self._make_sales_order()
		user = self._create_user("Garage Manager")
		frappe.set_user(user)
		try:
			result = preview(frappe.as_json({"garage_vehicle": self.vehicle.name}))
		finally:
			frappe.set_user("Administrator")
		group = next(
			row for row in result["groups"] if row["source_name"] == order.name
		)
		self.assertLessEqual(
			set(group),
			{
				"key",
				"source_doctype",
				"source_name",
				"customer",
				"vehicle",
				"company",
				"amount",
				"received_on",
				"delivered_on",
				"invoice_names",
				"documents",
				"still_in_garage",
				"stage",
			},
		)

	def test_unpermitted_document_is_not_leaked(self):
		order = self._make_sales_order()
		local_vehicle = self.vehicle.name
		full = build_preview({"garage_vehicle": local_vehicle})
		group = next(g for g in full["groups"] if g["source_name"] == order.name)
		denied = group["documents"][0]["name"]
		original = frappe.has_permission

		def fake(doctype, ptype="read", doc=None, *args, **kwargs):
			if doc == denied:
				return False
			return original(doctype, ptype, doc, *args, **kwargs)

		with mock.patch.object(frappe, "has_permission", side_effect=fake):
			filtered = build_preview({"garage_vehicle": local_vehicle})
		names = {
			doc["name"]
			for row in filtered["groups"]
			for doc in row["documents"]
		}
		self.assertNotIn(denied, names)

	def test_preview_leaves_counts_unchanged(self):
		order = self._make_sales_order()
		self._make_invoice_from_order(order)
		projects = frappe.db.count("Project")
		comments = frappe.db.count("Comment")
		build_preview({"garage_vehicle": self.vehicle.name})
		self.assertEqual(frappe.db.count("Project"), projects)
		self.assertEqual(frappe.db.count("Comment"), comments)

	def test_unknown_doctype_is_rejected(self):
		user = self._create_user("Garage Manager")
		frappe.set_user(user)
		try:
			self.assertRaises(
				frappe.ValidationError,
				assign_documents,
				"User",
				"Administrator",
			)
		finally:
			frappe.set_user("Administrator")

	def test_preview_filters_by_company(self):
		order = self._make_sales_order()
		result = build_preview(
			{"garage_vehicle": self.vehicle.name, "company": "_Test Company"}
		)
		self.assertNotIn(
			order.name,
			{group["source_name"] for group in result["groups"]},
		)

	def test_preview_is_read_only(self):
		order = self._make_sales_order()
		invoice = self._make_invoice_from_order(order)
		self._make_payment(invoice)
		before = frappe.db.count("Project")
		preview = self._preview()
		self.assertEqual(before, frappe.db.count("Project"))
		group = next(g for g in preview["groups"] if g["source_name"] == order.name)
		self.assertEqual(
			{doc["doctype"] for doc in group["documents"]},
			{"Sales Order", "Sales Invoice", "Payment Entry"},
		)
		self.assertEqual(group["vehicle"], self.vehicle.name)

	def test_commit_creates_historical_project_and_tags(self):
		order = self._make_sales_order()
		invoice = self._make_invoice_from_order(order)
		payment = self._make_payment(invoice)
		preview = self._preview()
		result = commit(preview)
		self.assertEqual(result["created"], 1)
		project = frappe.get_doc("Project", result["projects"][0])
		self.assertTrue(project.is_backfilled)
		self.assertEqual(project.garage_stage, "Delivered")
		self.assertEqual(project.status, "Completed")
		self.assertEqual(frappe.db.get_value("Sales Order", order.name, "project"), project.name)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "project"), project.name)
		self.assertEqual(frappe.db.get_value("Payment Entry", payment.name, "project"), project.name)
		self.assertEqual(
			frappe.db.get_value("Sales Invoice Item", {"parent": invoice.name}, "project"),
			project.name,
		)

	def test_commit_is_idempotent(self):
		order = self._make_sales_order()
		self._make_invoice_from_order(order)
		preview = self._preview()
		before = frappe.db.count("Project")
		commit(preview)
		second = commit(preview)
		self.assertEqual(second["created"], 0)
		self.assertEqual(frappe.db.count("Project"), before + 1)

	def test_preview_groups_direct_invoice(self):
		invoice = self._make_direct_invoice()
		preview = self._preview()
		keys = {group["key"] for group in preview["groups"]}
		self.assertIn(f"Sales Invoice:{invoice.name}", keys)

	def test_invoice_without_vehicle_is_skipped(self):
		invoice = self._make_direct_invoice(vehicle=False)
		preview = build_preview({"customer": self.customer.name})
		skipped = {(row["doctype"], row["name"]) for row in preview["skipped"]}
		self.assertIn(("Sales Invoice", invoice.name), skipped)

	def test_assign_to_existing_project(self):
		invoice = self._make_direct_invoice()
		project = self._make_project()
		result = assign_documents("Sales Invoice", invoice.name, project=project.name)
		self.assertEqual(result["project"], project.name)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "project"), project.name)
		self.assertEqual(
			frappe.db.get_value("Sales Invoice Item", {"parent": invoice.name}, "project"),
			project.name,
		)

	def test_customer_mismatch_is_blocked(self):
		invoice = self._make_direct_invoice()
		other = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Other {frappe.generate_hash(length=5)}"}
		).insert()
		other_vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"OTH-{frappe.generate_hash(length=5)}",
				"customer": other.name,
			}
		).insert()
		project = self._make_project(customer=other.name, vehicle=other_vehicle.name)
		self.assertRaises(
			frappe.ValidationError,
			assign_documents,
			"Sales Invoice",
			invoice.name,
			project.name,
		)

	def test_assign_open_job_keeps_stage(self):
		order = self._make_sales_order()
		result = assign_documents(
			"Sales Order", order.name, still_in_garage=1, stage="In Repair"
		)
		project = frappe.get_doc("Project", result["project"])
		self.assertEqual(project.status, "Open")
		self.assertEqual(project.garage_stage, "In Repair")
		self.assertFalse(project.job_closed)
