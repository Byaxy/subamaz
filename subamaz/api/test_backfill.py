# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import add_days, nowdate

from subamaz.api.backfill import (
	assign_documents,
	commit,
	create_batch,
	get_batch,
	preview,
	review_batch,
)
from subamaz.garage import backfill as service
from subamaz.testing import SubamazTestCase


class TestBackfillBatches(SubamazTestCase):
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

	def _batch(self, filters=None):
		name = create_batch(filters or {"garage_vehicle": self.vehicle.name})["batch"]
		review_batch(name, "backup-001", 1)
		return name

	def test_guest_and_operational_roles_cannot_create_batch(self):
		frappe.set_user("Guest")
		try:
			self.assertRaises(frappe.PermissionError, create_batch, {})
		finally:
			frappe.set_user("Administrator")
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"tech.bf.{frappe.generate_hash(length=5)}@example.com",
				"first_name": "Tech",
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": "Garage Technician"}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		try:
			self.assertRaises(frappe.PermissionError, create_batch, {})
		finally:
			frappe.set_user("Administrator")

	def test_preview_is_read_only(self):
		self._make_sales_order()
		batches = frappe.db.count("Garage Backfill Batch")
		projects = frappe.db.count("Project")
		preview({"garage_vehicle": self.vehicle.name})
		self.assertEqual(frappe.db.count("Garage Backfill Batch"), batches)
		self.assertEqual(frappe.db.count("Project"), projects)

	def test_create_batch_records_audit_only(self):
		order = self._make_sales_order()
		self._make_invoice_from_order(order)
		projects = frappe.db.count("Project")
		name = create_batch({"garage_vehicle": self.vehicle.name})["batch"]
		batch = frappe.get_doc("Garage Backfill Batch", name)
		self.assertEqual(batch.status, "Draft")
		self.assertTrue(batch.proposal_hash)
		self.assertTrue(any(item.source_name == order.name for item in batch.items))
		self.assertEqual(frappe.db.count("Project"), projects)

	def test_review_requires_backup_and_dry_run(self):
		name = create_batch({"garage_vehicle": self.vehicle.name})["batch"]
		self.assertRaises(frappe.ValidationError, review_batch, name)
		self.assertRaises(
			frappe.ValidationError, review_batch, name, "backup-001", 0
		)
		review_batch(name, "backup-001", 1)
		self.assertEqual(
			frappe.db.get_value("Garage Backfill Batch", name, "status"), "Reviewed"
		)

	def test_process_links_documents_and_is_idempotent(self):
		order = self._make_sales_order()
		invoice = self._make_invoice_from_order(order)
		name = self._batch()
		result = service.process_batch(name)
		self.assertEqual(result["status"], "Completed")
		project = frappe.db.get_value("Sales Order", order.name, "project")
		self.assertTrue(project)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "project"), project)
		self.assertEqual(
			frappe.db.get_value("Sales Invoice Item", {"parent": invoice.name}, "project"),
			project,
		)
		comments = frappe.db.count("Comment", {"reference_name": invoice.name})
		service.process_batch(name)
		self.assertEqual(
			frappe.db.count("Comment", {"reference_name": invoice.name}), comments
		)
		batch = get_batch(name)
		self.assertEqual(batch["status"], "Completed")

	def test_stale_fingerprint_becomes_conflict(self):
		order = self._make_sales_order()
		name = self._batch()
		other = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"OT-{frappe.generate_hash(length=5)}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
			}
		).insert()
		frappe.db.set_value("Sales Order", order.name, "garage_vehicle", other.name)
		service.process_batch(name)
		batch = get_batch(name)
		item = next(row for row in batch["items"] if row["source_name"] == order.name)
		self.assertEqual(item["status"], "Conflict")

	def test_counter_sale_is_skipped(self):
		invoice = self._make_direct_invoice(vehicle=False)
		name = create_batch({"customer": self.customer.name})["batch"]
		review_batch(name, "backup-001", 1)
		service.process_batch(name)
		batch = get_batch(name)
		item = next(row for row in batch["items"] if row["source_name"] == invoice.name)
		self.assertEqual(item["status"], "Skipped")

	def test_company_filter_excludes_other_company(self):
		order = self._make_sales_order()
		name = create_batch({"company": "_Test Company"})["batch"]
		batch = frappe.get_doc("Garage Backfill Batch", name)
		self.assertNotIn(order.name, {item.source_name for item in batch.items})

	def test_legacy_write_endpoints_are_disabled(self):
		self.assertRaises(frappe.PermissionError, commit, {})
		self.assertRaises(
			frappe.PermissionError, assign_documents, "Sales Order", "SAL-ORD-0001"
		)
