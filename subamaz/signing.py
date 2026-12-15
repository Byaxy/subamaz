import base64
import mimetypes

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

SIGNABLE_DOCTYPES = (
	"Sales Invoice",
	"Quotation",
	"Receipt",
	"Purchase Order",
	"Request for Quotation",
)
SETTINGS_DOCTYPE = "Garage Settings"
TEMPLATE_PATH = "subamaz/templates/print_formats/signature_block.html"
DEFAULT_DATE_COLOR = "#D32F2F"
DEFAULT_DATE_FORMAT = "%d %b %Y"


def apply_signing(doc, method=None):
	"""before_submit: snapshot the configured signatory and submit time."""
	settings = _settings()
	if not cint(settings.signing_enabled):
		return
	_ensure_ready(settings)
	doc.sbz_signed_by = settings.signing_user
	doc.sbz_signed_on = now_datetime()


def signature_block(doc):
	"""Jinja helper: render the combined stamp, date and signature for submitted docs."""
	if cint(doc.get("docstatus")) != 1:
		return ""
	signed_by = doc.get("sbz_signed_by")
	signed_on = doc.get("sbz_signed_on")
	if not signed_by or not signed_on:
		return ""

	settings = _settings()
	if not cint(settings.signing_enabled):
		return ""

	signature_uri = _data_uri(settings.signature)
	stamp_uri = _data_uri(settings.company_stamp)
	if not signature_uri and not stamp_uri:
		return ""

	date_format = settings.stamp_date_format or DEFAULT_DATE_FORMAT
	context = {
		"signature_uri": signature_uri,
		"stamp_uri": stamp_uri,
		"date_text": get_datetime(signed_on).strftime(date_format).upper(),
		"date_color": settings.stamp_date_color or DEFAULT_DATE_COLOR,
		"caption": _("Manager — Signature & Stamp"),
	}
	return frappe.render_template(TEMPLATE_PATH, context, is_path=True)


def _settings():
	return frappe.get_cached_doc(SETTINGS_DOCTYPE)


def _ensure_ready(settings):
	if not settings.signing_user or not frappe.db.get_value(
		"User", settings.signing_user, "enabled"
	):
		frappe.throw(
			_("Automatic signing is enabled but no active Signatory User is configured in Garage Settings.")
		)
	if not settings.signature or not settings.company_stamp:
		frappe.throw(
			_("Automatic signing is enabled but the Signature Image or Company Stamp Image is missing.")
		)


def _data_uri(file_url):
	if not file_url:
		return ""
	row = frappe.db.get_value(
		"File", {"file_url": file_url}, ["name", "modified", "file_name"], as_dict=True
	)
	if not row:
		return ""
	key = "sbz_signing_asset:{0}:{1}".format(row.name, row.modified)
	return frappe.cache.get_value(key, generator=lambda: _read_data_uri(row))


def _read_data_uri(row):
	file_doc = frappe.get_doc("File", row.name)
	content = file_doc.get_content()
	if isinstance(content, str):
		content = content.encode()
	mime = mimetypes.guess_type(row.file_name or file_doc.file_name or row.name)[0] or "image/png"
	return "data:{0};base64,{1}".format(mime, base64.b64encode(content).decode())
