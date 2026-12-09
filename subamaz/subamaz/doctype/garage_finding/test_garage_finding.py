import frappe

from subamaz.testing import SubamazTestCase


class TestGarageFinding(SubamazTestCase):
	def test_is_child_table(self):
		meta = frappe.get_meta("Garage Finding")
		self.assertTrue(meta.istable)
		self.assertEqual(meta.module, "Subamaz")

	def test_finding_required(self):
		self.assertTrue(frappe.get_meta("Garage Finding").get_field("finding").reqd)

	def test_select_options(self):
		meta = frappe.get_meta("Garage Finding")
		self.assertEqual(meta.get_field("found_by").options.split("\n"), [
			"Test Drive",
			"Inspection",
			"Computer Diagnosis",
		])
		self.assertEqual(meta.get_field("urgency").options.split("\n"), ["Now", "Soon", "Monitor"])
		self.assertEqual(meta.get_field("urgency").default, "Soon")
