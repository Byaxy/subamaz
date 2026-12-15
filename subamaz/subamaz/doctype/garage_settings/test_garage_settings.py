import base64
from unittest.mock import patch

import frappe
from frappe.utils.file_manager import save_file

from subamaz.api.branding import get_garage_abbr
from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Project Type", "Item", "Warehouse", "Cost Center", "Activity Type", "Sales Taxes and Charges Template"]

TINY_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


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


class TestGarageSettingsSigning(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=6)
		self.user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"signing.settings.{suffix}@example.com",
				"first_name": "Signing Manager",
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		).insert(ignore_permissions=True)
		self.private_file = save_file(
			f"settings-signature-{suffix}.png",
			TINY_PNG,
			"Garage Settings",
			"Garage Settings",
			is_private=1,
		)
		self.public_file = save_file(
			f"settings-public-{suffix}.png",
			TINY_PNG + suffix.encode(),
			"Garage Settings",
			"Garage Settings",
			is_private=0,
		)

	def _settings(self, **values):
		settings = frappe.get_single("Garage Settings")
		defaults = {
			"signing_enabled": 1,
			"signing_user": self.user.name,
			"signature": self.private_file.file_url,
			"company_stamp": self.private_file.file_url,
			"stamp_date_color": "#D32F2F",
			"stamp_date_format": "%d %b %Y",
		}
		defaults.update(values)
		settings.update(defaults)
		return settings

	def test_valid_signing_settings_save(self):
		settings = self._settings()
		settings.save(ignore_permissions=True)
		self.assertEqual(settings.signing_user, self.user.name)

	def test_rejects_public_signature_file(self):
		settings = self._settings(signature=self.public_file.file_url)
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)

	def test_rejects_invalid_color_and_date_format(self):
		settings = self._settings(stamp_date_color="red")
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)

		settings = self._settings(stamp_date_format="%Q")
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)

	def test_requires_user_and_images_when_enabled(self):
		settings = self._settings(signing_user=None)
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)

		settings = self._settings(company_stamp=None)
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)
