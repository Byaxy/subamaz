# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import add_days, nowdate

from subamaz.testing import SubamazTestCase, ignore_missing_dependency_doctypes

ignore_missing_dependency_doctypes()

from subamaz.api.reports import REPORT_REGISTRY, ensure_garage_reports, ensure_garage_workspace, run_report

COMPANY = "SubaMaz"


class TestReportsAPI(SubamazTestCase):
	def setUp(self):
		super().setUp()
		ensure_garage_reports()
		ensure_garage_workspace()
		self._ensure_item()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Report {suffix}"}
		).insert()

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

	def _create_user(self, role):
		suffix = frappe.generate_hash(length=5)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"report.{frappe.scrub(role)}.{suffix}@example.com",
				"first_name": role,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": role}],
			}
		)
		return user.insert(ignore_permissions=True).name

	def _make_invoice(self):
		currency = frappe.db.get_value("Company", COMPANY, "default_currency")
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = COMPANY
		invoice.customer = self.customer.name
		invoice.posting_date = nowdate()
		invoice.currency = currency
		invoice.conversion_rate = 1
		invoice.price_list_currency = currency
		invoice.plc_conversion_rate = 1
		invoice.append("items", {"item_code": "Labour", "qty": 1, "rate": 100})
		invoice.insert()
		invoice.submit()
		return invoice

	def _as(self, role):
		user = self._create_user(role)
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_run_report_returns_rows_and_columns(self):
		self._as("Garage Manager")
		result = run_report("Revenue by Month", filters={"company": COMPANY})
		self.assertIn("columns", result)
		self.assertIn("result", result)
		self.assertIn("pagination", result)
		self.assertIsInstance(result["columns"], list)

	def test_run_report_unknown_raises(self):
		self._as("Garage Manager")
		self.assertRaises(
			frappe.ValidationError,
			run_report,
			"Nonexistent Report XYZ",
			{"company": COMPANY},
		)

	def test_registry_reports_exist(self):
		self._as("Garage Manager")
		for name in REPORT_REGISTRY:
			result = run_report(name, filters={"company": COMPANY})
			self.assertIn("columns", result, f"{name} missing columns")

	def test_guest_cannot_run_report(self):
		frappe.set_user("Guest")
		try:
			self.assertRaises(
				frappe.PermissionError, run_report, "Revenue by Month", {"company": COMPANY}
			)
		finally:
			frappe.set_user("Administrator")

	def test_operational_roles_cannot_run_report(self):
		for role in (
			"Garage Reception",
			"Garage Technician",
			"Garage Inspector",
			"Garage Supervisor",
			"Garage Service Advisor",
		):
			self._as(role)
			self.assertRaises(
				frappe.PermissionError,
				run_report,
				"Revenue by Month",
				{"company": COMPANY},
			)
			frappe.set_user("Administrator")

	def test_company_is_required(self):
		self._as("Garage Manager")
		self.assertRaises(frappe.ValidationError, run_report, "Revenue by Month", {})

	def test_cross_company_data_is_not_returned(self):
		invoice = self._make_invoice()
		self._as("Garage Manager")
		result = run_report("Outstanding Receivables", filters={"company": COMPANY})
		self.assertIn(invoice.name, {row["invoice"] for row in result["result"]})
		frappe.set_user("Administrator")

		other = "_Test Company"
		if frappe.db.exists("Company", other):
			frappe.set_user(self._create_user("Garage Manager"))
			try:
				result = run_report(
					"Outstanding Receivables", filters={"company": other}
				)
				self.assertNotIn(
					invoice.name, {row["invoice"] for row in result["result"]}
				)
			finally:
				frappe.set_user("Administrator")
		else:
			frappe.set_user(self._create_user("Garage Manager"))
			try:
				self.assertRaises(
					frappe.ValidationError,
					run_report,
					"Outstanding Receivables",
					{"company": other},
				)
			finally:
				frappe.set_user("Administrator")

	def test_unknown_filter_is_rejected(self):
		self._as("Garage Manager")
		self.assertRaises(
			frappe.ValidationError,
			run_report,
			"Revenue by Month",
			{"company": COMPANY, "bogus": 1},
		)

	def test_date_range_is_capped(self):
		self._as("Garage Manager")
		self.assertRaises(
			frappe.ValidationError,
			run_report,
			"Revenue by Month",
			{
				"company": COMPANY,
				"from_date": add_days(nowdate(), -800),
				"to_date": nowdate(),
			},
		)

	def test_stock_count_variance_is_disabled(self):
		self._as("Garage Manager")
		self.assertRaises(
			frappe.ValidationError,
			run_report,
			"Stock Count Variance",
			{"company": COMPANY},
		)

	def test_payment_summary_separates_payment_types(self):
		self._as("Garage Manager")
		result = run_report("Payment Summary", filters={"company": COMPANY})
		fieldnames = {col["fieldname"] for col in result["columns"]}
		self.assertIn("type", fieldnames)
		for row in result["result"]:
			self.assertIn(row["type"], {"Receive", "Pay", "Internal Transfer"})
