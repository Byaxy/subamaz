from unittest.mock import patch

import frappe

from subamaz.api.branding import get_garage_abbr
from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Project Type", "Item", "Warehouse", "Cost Center", "Activity Type", "Sales Taxes and Charges Template"]


class TestGarageSettings(SubamazTestCase):
	def test_is_singleton(self):
		meta = frappe.get_meta("Garage Settings")
		self.assertEqual(meta.issingle, 1)
		self.assertEqual(meta.module, "Subamaz")

	def test_defaults(self):
		settings = frappe.get_single("Garage Settings")
		self.assertEqual(settings.default_warranty_days, 30)
		self.assertEqual(settings.enable_checkup_fee, 1)
		self.assertEqual(settings.job_naming_series, "JOB-.YYYY.-.####")
		self.assertEqual(settings.company, "SubaMaz")
		self.assertEqual(settings.project_type, "Vehicle Repair")

	def test_legacy_fields_removed(self):
		meta = frappe.get_meta("Garage Settings")
		for fieldname in (
			"project_duration_threshold_days",
			"project_cost_threshold",
			"reminder_mileage_interval",
			"reminder_days_interval",
			"enable_satisfaction_survey",
			"survey_email_body",
			"reception_photo_requirements",
			"job_part_item",
			"manager_name",
			"manager_signature",
		):
			self.assertIsNone(meta.get_field(fieldname), fieldname)

	def test_garage_manager_permission(self):
		permissions = frappe.get_meta("Garage Settings").permissions
		manager = next((p for p in permissions if p.role == "Garage Manager"), None)
		self.assertIsNotNone(manager)
		self.assertTrue(manager.read)
		self.assertTrue(manager.write)
		self.assertTrue(manager.delete)

	def test_branding_fields_moved_and_old_doctype_removed(self):
		self.assertFalse(frappe.db.exists("DocType", "Garage Branding Settings"))
		meta = frappe.get_meta("Garage Settings")
		for fieldname in (
			"garage_name",
			"tagline",
			"motto",
			"logo",
			"favicon",
			"address",
			"phone",
			"email",
			"website",
		):
			self.assertIsNotNone(meta.get_field(fieldname), fieldname)

	def test_login_context_injects_branding_and_abbr(self):
		from subamaz.www.login import get_context

		frappe.db.set_single_value("Garage Settings", "garage_name", "SubaMaz")
		context = frappe._dict()
		with patch("frappe.www.login.get_context") as mock_orig:
			get_context(context)
		mock_orig.assert_called_once()
		self.assertEqual(context.abbr, "SM")
		self.assertEqual(context.branding.garage_name, "SubaMaz")

	def test_get_garage_abbr_uses_company_abbr(self):
		frappe.db.set_single_value("Garage Settings", "garage_name", "SubaMaz")
		self.assertEqual(get_garage_abbr(), "SM")

	def test_get_garage_abbr_derived_from_name(self):
		frappe.db.set_single_value("Garage Settings", "garage_name", "SubaMaz Garage")
		self.assertEqual(get_garage_abbr(), "SG")
