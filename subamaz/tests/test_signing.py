import base64
from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime
from frappe.utils.file_manager import save_file

from subamaz.signing import SIGNABLE_DOCTYPES, apply_signing, signature_block
from subamaz.testing import SubamazTestCase

TINY_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class TestSigning(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=6)
		self.user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"signer.{suffix}@example.com",
				"first_name": "Jane Manager",
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		).insert(ignore_permissions=True)
		self.signature = save_file(
			f"signature-{suffix}.png",
			TINY_PNG,
			"Garage Settings",
			"Garage Settings",
			is_private=1,
		)
		self.stamp = save_file(
			f"stamp-{suffix}.png",
			TINY_PNG,
			"Garage Settings",
			"Garage Settings",
			is_private=1,
		)

	def _configure(self, enabled=1, **overrides):
		settings = frappe.get_single("Garage Settings")
		values = {
			"signing_enabled": enabled,
			"signing_user": self.user.name,
			"signature": self.signature.file_url,
			"company_stamp": self.stamp.file_url,
			"stamp_date_color": "#D32F2F",
			"stamp_date_format": "%d %b %Y",
		}
		values.update(overrides)
		settings.update(values)
		settings.save(ignore_permissions=True)
		return settings

	def _signed_doc(self, **overrides):
		doc = frappe._dict(
			doctype="Sales Invoice",
			docstatus=1,
			sbz_signed_by=self.user.name,
			sbz_signed_on=now_datetime(),
		)
		doc.update(overrides)
		return doc

	def test_signing_custom_fields_exist_on_targets(self):
		for doctype in SIGNABLE_DOCTYPES:
			with self.subTest(doctype=doctype):
				meta = frappe.get_meta(doctype)
				for fieldname in ("sbz_signed_by", "sbz_signed_on"):
					field = meta.get_field(fieldname)
					self.assertIsNotNone(field, f"{doctype} missing {fieldname}")
					self.assertEqual(field.read_only, 1)
					self.assertEqual(field.no_copy, 1)
					self.assertEqual(field.print_hide, 1)

	def test_submit_hooks_registered_for_targets(self):
		doc_events = frappe.get_hooks("doc_events")
		for doctype in SIGNABLE_DOCTYPES:
			with self.subTest(doctype=doctype):
				handlers = doc_events.get(doctype, {}).get("before_submit", [])
				if isinstance(handlers, str):
					handlers = [handlers]
				self.assertIn("subamaz.signing.apply_signing", handlers)
		self.assertIn(
			"subamaz.garage.stock.validate_sales_invoice_route",
			doc_events["Sales Invoice"]["before_submit"],
		)

	def test_apply_signing_sets_signatory_and_time(self):
		self._configure()
		doc = frappe._dict(doctype="Sales Invoice")
		apply_signing(doc)
		self.assertEqual(doc.sbz_signed_by, self.user.name)
		self.assertIsInstance(doc.sbz_signed_on, datetime)

	def test_apply_signing_skips_when_disabled(self):
		self._configure(enabled=0)
		doc = frappe._dict(doctype="Sales Invoice")
		apply_signing(doc)
		self.assertFalse(doc.get("sbz_signed_by"))

	def test_apply_signing_requires_active_user_and_images(self):
		settings = frappe._dict(
			signing_enabled=1,
			signing_user=None,
			signature="/private/files/sig.png",
			company_stamp="/private/files/stamp.png",
		)
		with patch("subamaz.signing._settings", return_value=settings):
			with self.assertRaises(frappe.ValidationError):
				apply_signing(frappe._dict(doctype="Sales Invoice"))

		settings.signing_user = self.user.name
		settings.signature = None
		with patch("subamaz.signing._settings", return_value=settings):
			with self.assertRaises(frappe.ValidationError):
				apply_signing(frappe._dict(doctype="Sales Invoice"))

	def test_signature_block_empty_until_submitted_and_signed(self):
		self._configure()
		for doc in (
			self._signed_doc(docstatus=0),
			self._signed_doc(docstatus=2),
			self._signed_doc(sbz_signed_by=None),
			self._signed_doc(sbz_signed_on=None),
		):
			self.assertEqual(signature_block(doc), "")

	def test_signature_block_empty_when_disabled(self):
		self._configure(enabled=0)
		self.assertEqual(signature_block(self._signed_doc()), "")

	def test_signature_block_renders_single_overlay_mark(self):
		self._configure()
		doc = self._signed_doc(sbz_signed_on=datetime(2026, 11, 30, 9, 30))
		html = signature_block(doc)
		self.assertEqual(html.count("data:image/png;base64,"), 2)
		self.assertIn("30 NOV 2026", html)
		self.assertIn("#D32F2F", html)
		self.assertIn('class="suba-auth" style="flex:1;', html)
		self.assertIn("position:relative; width:48mm; height:32mm;", html)
		self.assertIn("position:absolute; inset:0; display:block; width:100%; height:100%;", html)
		self.assertIn(
			"position:absolute; left:22.59%; top:42.13%; display:block; width:46.1%; height:auto; "
			"transform:rotate(-20deg); transform-origin:center center;",
			html,
		)
		self.assertIn("Manager — Signature &amp; Stamp", html)
		self.assertNotIn("Jane Manager", html)
		self.assertNotIn("Garage Manager", html)
		self.assertLess(html.index("suba-auth-stamp-img"), html.index("suba-auth-date"))
		self.assertLess(html.index("suba-auth-date"), html.index("suba-auth-signature"))
		self.assertLess(html.index("suba-auth-signature"), html.index("suba-auth-caption"))
		self.assertLess(html.index("suba-auth-mark"), html.index("suba-auth-caption"))

	def test_signature_block_date_changes_with_document(self):
		self._configure()
		first = signature_block(self._signed_doc(sbz_signed_on=datetime(2026, 11, 30, 9, 30)))
		second = signature_block(self._signed_doc(sbz_signed_on=datetime(2026, 12, 15, 9, 30)))
		self.assertIn("30 NOV 2026", first)
		self.assertNotIn("15 DEC 2026", first)
		self.assertIn("15 DEC 2026", second)
		self.assertNotIn("30 NOV 2026", second)

	def test_signature_block_available_in_jinja(self):
		self._configure()
		doc = self._signed_doc(sbz_signed_on=datetime(2026, 11, 30, 9, 30))
		html = frappe.render_template(
			'{{ signature_block(doc) or "fallback" }}',
			{"doc": doc},
		)
		self.assertIn("suba-auth", html)
		self.assertNotIn("fallback", html)

		draft = self._signed_doc(docstatus=0)
		fallback = frappe.render_template(
			'{{ signature_block(doc) or "fallback" }}',
			{"doc": draft},
		)
		self.assertEqual(fallback.strip(), "fallback")

	def test_signature_macro_keeps_inline_half_width(self):
		html = frappe.render_template(
			'{% from "subamaz/templates/print_formats/macros.html" import subamaz_signature %}'
			'{{ subamaz_signature("Customer — Signature") }}',
			{},
			is_path=False,
		)
		self.assertIn('<div class="suba-signature" style="flex:1;">Customer — Signature</div>', html)

	def test_target_templates_use_signature_block_only_in_internal_slot(self):
		from pathlib import Path

		root = Path(__file__).parents[1]
		templates = (
			"sales_invoice.html",
			"proforma_invoice.html",
			"receipt.html",
			"purchase_order.html",
			"request_for_quotation.html",
		)
		for name in templates:
			with self.subTest(template=name):
				text = (root / "templates" / "print_formats" / name).read_text()
				self.assertEqual(text.count("signature_block(doc)"), 1)
				self.assertEqual(text.count("subamaz_signature("), 2)
				self.assertIn(
					'signature_block(doc) or subamaz_signature("Manager — Signature & Stamp")',
					text,
				)
				self.assertIn(
					'<div class="suba-signatures" style="display:flex; align-items:flex-end; gap:10mm;">',
					text,
				)
				for old_label in (
					"Prepared by (Sales)",
					"Prepared by (Service Advisor)",
					"Received by (Cashier)",
					"Authorized by (Purchasing)",
					"Requested by (Purchasing)",
				):
					self.assertNotIn(old_label, text)
