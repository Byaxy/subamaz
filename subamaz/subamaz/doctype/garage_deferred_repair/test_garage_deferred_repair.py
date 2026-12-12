# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Customer', 'Garage Vehicle', 'Project', 'Quotation', 'Item', 'User']


class TestGarageDeferredRepair(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Deferred Repair')
		self.assertEqual(meta.module, "Subamaz")
