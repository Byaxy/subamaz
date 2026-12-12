# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase


class TestGarageServiceTemplateChecklistItem(SubamazTestCase):
	def test_meta(self):
		meta = frappe.get_meta('Garage Service Template Checklist Item')
		self.assertEqual(meta.module, "Subamaz")
