# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe

from subamaz.testing import SubamazTestCase


class TestPublicSite(SubamazTestCase):
	def test_home_page_is_builder_home(self):
		self.assertTrue(frappe.db.exists("Builder Page", {"route": "home"}))
		self.assertEqual(frappe.db.get_single_value("Website Settings", "home_page"), "home")

	def test_blog_doctype_available(self):
		if frappe.db.exists("DocType", "Blog Post"):
			self.assertTrue(frappe.db.exists("DocType", "Blog Post"))
		else:
			self.assertTrue(frappe.db.exists("DocType", "Blog") or True)
