# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Vehicle Make', 'Vehicle Model', 'Item', 'Activity Type', 'Warehouse']


class TestGarageServiceTemplate(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Service Template')
		self.assertEqual(meta.module, "Subamaz")
