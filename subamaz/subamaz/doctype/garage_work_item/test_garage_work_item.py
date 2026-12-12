import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Item", "Item Group", "UOM", "Warehouse", "Task", "Stock Entry"]


class TestGarageWorkItem(SubamazTestCase):
	def test_is_child_table(self):
		meta = frappe.get_meta("Garage Work Item")
		self.assertTrue(meta.istable)
		self.assertEqual(meta.module, "Subamaz")

	def test_required_fields(self):
		meta = frappe.get_meta("Garage Work Item")
		self.assertTrue(meta.get_field("qty").reqd)
		self.assertTrue(meta.get_field("description").reqd)

	def test_qty_default_and_kind_options(self):
		meta = frappe.get_meta("Garage Work Item")
		self.assertEqual(meta.get_field("qty").default, "1")
		self.assertEqual(
			meta.get_field("kind").options.split("\n"),
			["Part", "Labour", "Outsourced", "Other"],
		)
