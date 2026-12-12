# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Item', 'Warehouse']


class TestGarageServiceTemplatePart(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Service Template Part')
		self.assertEqual(meta.module, "Subamaz")
