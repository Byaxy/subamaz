# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import add_days, flt, nowdate

from subamaz.api.backfill import create_batch, get_batch, review_batch
from subamaz.garage import backfill as service
from subamaz.testing import SubamazTestCase

COMPANY = "SubaMaz"
WAREHOUSE = "Stores - SM"


class TestBackfillReconciliation(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Recon {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"RC-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
			}
		).insert()
		self._ensure_item("Labour", stock=0)

	def _ensure_item(self, code, stock=0):
		if frappe.db.exists("Item", code):
			return
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": stock,
				"is_sales_item": 1,
				"is_purchase_item": 1,
			}
		).insert(ignore_permissions=True)

	def _currency(self):
		return frappe.db.get_value("Company", COMPANY, "default_currency")

	def _invoice(self, item_code="Labour", update_stock=0, qty=1, rate=100):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = COMPANY
		invoice.customer = self.customer.name
		invoice.posting_date = nowdate()
		invoice.garage_vehicle = self.vehicle.name
		invoice.update_stock = update_stock
		invoice.currency = self._currency()
		invoice.conversion_rate = 1
		invoice.price_list_currency = invoice.currency
		invoice.plc_conversion_rate = 1
		row = {"item_code": item_code, "qty": qty, "rate": rate}
		if update_stock:
			row["warehouse"] = WAREHOUSE
		invoice.append("items", row)
		invoice.insert()
		invoice.submit()
		return invoice

	def _batch(self, tag_sle=0):
		name = create_batch({"garage_vehicle": self.vehicle.name})["batch"]
		if tag_sle:
			frappe.db.set_value("Garage Backfill Batch", name, "tag_sle", 1)
		review_batch(name, "backup-001", 1)
		return name

	def test_gl_amounts_and_outstanding_are_unchanged(self):
		invoice = self._invoice()
		before = frappe.db.sql(
			"SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM `tabGL Entry` WHERE voucher_no=%s AND is_cancelled=0",
			invoice.name,
		)[0]
		outstanding = flt(invoice.outstanding_amount)
		name = self._batch()
		service.process_batch(name)
		after = frappe.db.sql(
			"SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0) FROM `tabGL Entry` WHERE voucher_no=%s AND is_cancelled=0",
			invoice.name,
		)[0]
		self.assertEqual(before, after)
		self.assertEqual(
			flt(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount")),
			outstanding,
		)

	def test_optional_sle_tagging_preserves_quantities(self):
		self._ensure_item("_Test Recon Part", stock=1)
		receipt = frappe.new_doc("Stock Entry")
		receipt.purpose = "Material Receipt"
		receipt.stock_entry_type = "Material Receipt"
		receipt.company = COMPANY
		receipt.to_warehouse = WAREHOUSE
		receipt.append(
			"items",
			{
				"item_code": "_Test Recon Part",
				"qty": 10,
				"t_warehouse": WAREHOUSE,
				"basic_rate": 50,
			},
		)
		receipt.insert()
		receipt.submit()
		invoice = self._invoice("_Test Recon Part", update_stock=1, qty=2, rate=100)
		before = frappe.db.sql(
			"SELECT COALESCE(SUM(actual_qty),0) FROM `tabStock Ledger Entry` WHERE voucher_no=%s",
			invoice.name,
		)[0][0]
		name = self._batch(tag_sle=1)
		service.process_batch(name)
		project = frappe.db.get_value("Sales Invoice", invoice.name, "project")
		self.assertTrue(project)
		after = frappe.db.sql(
			"SELECT COALESCE(SUM(actual_qty),0) FROM `tabStock Ledger Entry` WHERE voucher_no=%s",
			invoice.name,
		)[0][0]
		self.assertEqual(before, after)
		self.assertEqual(
			frappe.db.sql(
				"SELECT COUNT(*) FROM `tabStock Ledger Entry` WHERE voucher_no=%s AND IFNULL(project,'')=''",
				invoice.name,
			)[0][0],
			0,
		)

	def test_second_run_changes_nothing(self):
		invoice = self._invoice()
		name = self._batch()
		service.process_batch(name)
		first = get_batch(name)
		comments = frappe.db.count("Comment", {"reference_name": invoice.name})
		service.process_batch(name)
		second = get_batch(name)
		self.assertEqual(
			frappe.db.count("Comment", {"reference_name": invoice.name}), comments
		)
		self.assertEqual(first["reconciliation"], second["reconciliation"])
