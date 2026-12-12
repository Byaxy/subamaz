# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase, ignore_missing_dependency_doctypes

ignore_missing_dependency_doctypes()


class TestReportsCross(SubamazTestCase):
	def test_ensure_creates_reports_and_garage_workspace(self):
		from subamaz.api.reports import REPORT_REGISTRY, ensure_garage_reports, ensure_garage_workspace

		ensure_garage_reports()
		ensure_garage_workspace()

		self.assertEqual(len(REPORT_REGISTRY), 5)
		for report_name in REPORT_REGISTRY:
			self.assertTrue(
				frappe.db.exists("Report", report_name), f"Report {report_name} missing"
			)
		self.assertNotIn("Stock Count Variance", REPORT_REGISTRY)

		self.assertTrue(frappe.db.exists("Workspace", "Garage Overview"))
		for card in ("Outstanding Invoices", "Revenue This Month"):
			self.assertTrue(frappe.db.exists("Number Card", card), f"Number Card {card} missing")
		for removed in ("Active Job Cards", "Jobs Completed This Month"):
			self.assertFalse(frappe.db.exists("Number Card", removed), f"Number Card {removed} should be gone")
		self.assertTrue(frappe.db.exists("Dashboard Chart", "Revenue Trend"))
