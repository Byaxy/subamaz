# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase, ignore_missing_dependency_doctypes

ignore_missing_dependency_doctypes()

from subamaz.api.reports import run_report


class TestReportsAPI(SubamazTestCase):
	def setUp(self):
		super().setUp()
		# ensure reports/workspace exist (seeded in previous phase)
		from subamaz.api.reports import ensure_garage_reports, ensure_garage_workspace

		ensure_garage_reports()
		ensure_garage_workspace()

	def _create_user(self, role):
		email = f"test.{frappe.scrub(role)}.rpt_{frappe.generate_hash(length=4)}@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": role,
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": role}],
				}
			)
			user.insert(ignore_permissions=True)
		return email

	def _create_manager_user(self):
		return self._create_user("Garage Manager")

	def test_run_report_returns_rows_and_columns(self):
		user = self._create_manager_user()
		frappe.set_user(user)
		try:
			result = run_report("Revenue by Month", filters={})
			self.assertIn("columns", result)
			self.assertIn("result", result)
			self.assertTrue(isinstance(result["columns"], list))
		finally:
			frappe.set_user("Administrator")

	def test_run_report_unknown_raises(self):
		user = self._create_manager_user()
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.ValidationError, run_report, "Nonexistent Report XYZ", {})
		finally:
			frappe.set_user("Administrator")

	def test_run_report_all_twelve_exist(self):
		user = self._create_manager_user()
		frappe.set_user(user)
		try:
			names = [
				"Job Turnaround Time",
				"Jobs Completed",
				"Technician Productivity",
				"Repairs by Type",
				"Parts Usage",
				"Slow Moving Parts",
				"Stock Count Variance",
				"Stock Transfers",
				"Revenue by Month",
				"Payment Summary",
				"Outstanding Receivables",
				"Customer Statement Summary",
			]
			for name in names:
				result = run_report(name, filters={})
				self.assertIn("columns", result, f"{name} missing columns")
		finally:
			frappe.set_user("Administrator")
