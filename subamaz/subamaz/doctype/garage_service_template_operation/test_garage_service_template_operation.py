# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Item', 'Activity Type']


class TestGarageServiceTemplateOperation(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Service Template Operation')
		self.assertEqual(meta.module, "Subamaz")
