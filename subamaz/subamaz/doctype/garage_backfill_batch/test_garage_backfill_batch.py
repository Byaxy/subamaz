# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ['Customer', 'Garage Vehicle', 'Project', 'Company', 'Sales Order', 'Sales Invoice', 'Payment Entry', 'User']


class TestGarageBackfillBatch(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Backfill Batch')
		self.assertEqual(meta.module, "Subamaz")
