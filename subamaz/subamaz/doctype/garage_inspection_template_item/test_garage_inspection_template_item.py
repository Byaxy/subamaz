# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Item']


class TestGarageInspectionTemplateItem(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Inspection Template Item')
		self.assertEqual(meta.module, "Subamaz")
