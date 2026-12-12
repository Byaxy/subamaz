# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Sales Invoice", "Company", "Customer"]


class TestGarageCreditRelease(SubamazTestCase):
	def test_is_child_table(self):
		meta = frappe.get_meta("Garage Credit Release")
		self.assertTrue(meta.istable)
		self.assertEqual(meta.module, "Subamaz")

	def test_evidence_fields_are_required(self):
		meta = frappe.get_meta("Garage Credit Release")
		for fieldname in ("sales_invoice", "approved_outstanding_amount", "reason"):
			self.assertTrue(meta.get_field(fieldname).reqd, fieldname)
		for fieldname in ("released_by", "released_on"):
			self.assertTrue(meta.get_field(fieldname).read_only, fieldname)
