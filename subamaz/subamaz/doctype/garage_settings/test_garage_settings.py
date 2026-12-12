import frappe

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
