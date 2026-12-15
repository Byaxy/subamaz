# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Employee', 'User']


class TestGarageProjectTechnician(SubamazTestCase):
	def test_is_child(self):
		meta = frappe.get_meta('Garage Project Technician')
		self.assertTrue(meta.istable)
