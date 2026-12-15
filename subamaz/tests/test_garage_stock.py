# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import flt, nowdate

from subamaz.api.garage import (
	approve,
	check_in,
	get_part_rows,
	get_return_rows,
	issue_parts,
	make_invoice,
	make_quotation,
	qc_pass,
	request_parts,
	return_parts,
	save_work_items,
	send_quotation,
	start_work,
	submit_stock_entry,
	work_done,
)
from subamaz.testing import SubamazTestCase

COMPANY = "SubaMaz"
WAREHOUSE = "Stores - SM"


class TestGarageStock(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Stock {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"ST-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.stock_item = self._stock_item()
		self._employee()

	def _stock_item(self):
		code = f"_Test H3 Part {frappe.generate_hash(length=5)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": "H3 Part",
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"is_sales_item": 1,
				"is_purchase_item": 1,
			}
		).insert(ignore_permissions=True)
		return code

	def _employee(self):
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Stock Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": COMPANY,
			}
		).insert(ignore_permissions=True).name

	def _receive(self, qty=10, rate=100):
		entry = frappe.new_doc("Stock Entry")
		entry.purpose = "Material Receipt"
		entry.stock_entry_type = "Material Receipt"
		entry.company = COMPANY
		entry.to_warehouse = WAREHOUSE
		entry.append(
			"items",
			{
				"item_code": self.stock_item,
				"qty": qty,
				"t_warehouse": WAREHOUSE,
				"basic_rate": rate,
				"valuation_rate": rate,
			},
		)
		entry.insert()
		entry.submit()
		return entry.name

	def _approved_job(self, part_qty=2):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project,
			items=[
				{"item_code": self.stock_item, "qty": part_qty, "rate": 150},
				{"item_code": "Labour", "qty": 1, "rate": 100},
			],
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		start_work(project, technician=self._employee())
		return project

	def _work_item(self, project, item_code):
		row = frappe.db.get_value(
			"Garage Work Item",
			{"parent": project, "item": item_code},
			["name", "qty"],
			as_dict=True,
		)
		return row

	def _sle_qty(self, project):
		return flt(
			frappe.db.sql(
				"""
				SELECT COALESCE(SUM(actual_qty), 0)
				FROM `tabStock Ledger Entry`
				WHERE item_code = %s AND project = %s AND is_cancelled = 0
				""",
				(self.stock_item, project),
			)[0][0]
		)

	def _complete(self, project):
		doc = frappe.get_doc("Project", project)
		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		qc_pass(project)

	def test_issue_gives_one_outward_sle_and_si_does_not_move_stock(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = self._work_item(project, self.stock_item)

		entry = issue_parts(
			project,
			[{"item_code": self.stock_item, "qty": 2, "work_item": row.name}],
		)["stock_entry"]
		submit_stock_entry(entry)

		self.assertEqual(self._sle_qty(project), -2)
		self.assertEqual(
			flt(frappe.db.get_value("Garage Work Item", row.name, "issued_qty")), 2
		)
		project_doc = frappe.get_doc("Project", project)
		self.assertGreaterEqual(flt(project_doc.total_consumed_material_cost), 200)

		self._complete(project)
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		self.assertEqual(invoice.update_stock, 0)
		before = self._sle_qty(project)
		invoice.submit()
		self.assertEqual(self._sle_qty(project), before)

	def test_return_creates_one_incoming_sle(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = self._work_item(project, self.stock_item)
		entry = issue_parts(
			project,
			[{"item_code": self.stock_item, "qty": 2, "work_item": row.name}],
		)["stock_entry"]
		submit_stock_entry(entry)

		returned = return_parts(
			entry, [{"item_code": self.stock_item, "qty": 1, "work_item": row.name}]
		)["stock_entry"]
		submit_stock_entry(returned)

		self.assertEqual(self._sle_qty(project), -1)
		self.assertEqual(
			flt(frappe.db.get_value("Garage Work Item", row.name, "returned_qty")), 1
		)

	def test_issue_retry_returns_same_entry(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = self._work_item(project, self.stock_item)
		rows = [{"item_code": self.stock_item, "qty": 2, "work_item": row.name}]
		first = issue_parts(project, rows)["stock_entry"]
		second = issue_parts(project, rows)["stock_entry"]
		self.assertEqual(first, second)

	def test_invoice_update_stock_is_rejected_for_garage_parts(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		self._complete(project)
		invoice = frappe.get_doc("Sales Invoice", make_invoice(project)["sales_invoice"])
		invoice.update_stock = 1
		self.assertRaises(frappe.ValidationError, invoice.submit)

	def test_credit_note_alone_does_not_restore_stock(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = self._work_item(project, self.stock_item)
		entry = issue_parts(
			project,
			[{"item_code": self.stock_item, "qty": 2, "work_item": row.name}],
		)["stock_entry"]
		submit_stock_entry(entry)
		before = self._sle_qty(project)

		credit = frappe.new_doc("Sales Invoice")
		credit.company = COMPANY
		credit.customer = self.customer.name
		credit.project = project
		credit.is_return = 1
		credit.update_stock = 0
		credit.posting_date = nowdate()
		currency = frappe.db.get_value("Company", COMPANY, "default_currency")
		credit.currency = currency
		credit.conversion_rate = 1
		credit.price_list_currency = currency
		credit.plc_conversion_rate = 1
		credit.append("items", {"item_code": self.stock_item, "qty": -1, "rate": 150})
		credit.insert()
		credit.submit()

		self.assertEqual(self._sle_qty(project), before)


	def test_part_rows_only_stock_work_items(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		rows = get_part_rows(project, "issue")
		self.assertEqual({row["item_code"] for row in rows}, {self.stock_item})
		self.assertEqual(flt(rows[0]["required_qty"]), 2)
		self.assertEqual(flt(rows[0]["pending_qty"]), 2)
		self.assertTrue(rows[0]["work_item"])

	def test_request_parts_is_optional_and_does_not_block_issue(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = get_part_rows(project, "request")[0]
		request_parts(
			project, [{"work_item": row["work_item"], "qty": 1}], "Material Issue"
		)
		request_view = get_part_rows(project, "request")[0]
		self.assertEqual(flt(request_view["pending_qty"]), 1)
		# Issue is independent of the optional request.
		entry = issue_parts(
			project,
			[{"work_item": row["work_item"], "qty": 2}],
		)["stock_entry"]
		submit_stock_entry(entry)
		self.assertEqual(self._sle_qty(project), -2)

	def test_issue_rejects_arbitrary_or_over_pending_rows(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = get_part_rows(project, "issue")[0]
		self.assertRaises(
			frappe.ValidationError,
			issue_parts,
			project,
			[{"item_code": "Labour", "qty": 1}],
		)
		self.assertRaises(
			frappe.ValidationError,
			issue_parts,
			project,
			[{"work_item": row["work_item"], "qty": 3}],
		)

	def test_issue_merges_existing_draft(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = get_part_rows(project, "issue")[0]
		entry = issue_parts(project, [{"work_item": row["work_item"], "qty": 1}])["stock_entry"]
		again = issue_parts(project, [{"work_item": row["work_item"], "qty": 1}])["stock_entry"]
		self.assertEqual(entry, again)
		doc = frappe.get_doc("Stock Entry", entry)
		self.assertEqual(flt(doc.items[0].qty), 2)

	def test_return_rows_and_over_return_guard(self):
		self._receive(10, 100)
		project = self._approved_job(part_qty=2)
		row = get_part_rows(project, "issue")[0]
		entry = issue_parts(
			project, [{"work_item": row["work_item"], "qty": 2}]
		)["stock_entry"]
		submit_stock_entry(entry)
		returnable = get_return_rows(entry)
		self.assertEqual(len(returnable), 1)
		self.assertEqual(flt(returnable[0]["returnable_qty"]), 2)
		self.assertRaises(
			frappe.ValidationError,
			return_parts,
			entry,
			[
				{
					"item_code": self.stock_item,
					"work_item": row["work_item"],
					"qty": 3,
				}
			],
		)
