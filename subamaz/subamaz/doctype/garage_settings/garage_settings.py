import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
STRFTIME_DIRECTIVES = set("aAbBdeFgGhHIjmMnprRStTuUVwWxXyYzZ%")


class GarageSettings(Document):
	def validate(self):
		self._validate_signing_settings()

	def _validate_signing_settings(self):
		self._validate_private_image(_("Signature Image"), self.signature)
		self._validate_private_image(_("Company Stamp Image"), self.company_stamp)
		self._validate_stamp_color()
		self._validate_stamp_date_format()
		if not cint(self.signing_enabled):
			return
		if not self.signing_user:
			frappe.throw(_("Signatory User is required when automatic signing is enabled."))
		if not frappe.db.get_value("User", self.signing_user, "enabled"):
			frappe.throw(_("Signatory User {0} must be an enabled user.").format(self.signing_user))
		if not self.signature:
			frappe.throw(_("Signature Image is required when automatic signing is enabled."))
		if not self.company_stamp:
			frappe.throw(_("Company Stamp Image is required when automatic signing is enabled."))

	def _validate_private_image(self, label, file_url):
		if not file_url:
			return
		file = frappe.db.get_value(
			"File", {"file_url": file_url}, ["name", "is_private"], as_dict=True
		)
		if not file:
			frappe.throw(_("{0} does not exist.").format(label))
		if not cint(file.is_private):
			frappe.throw(
				_("{0} must be uploaded as a private file. Re-upload it with Private enabled.").format(label)
			)

	def _validate_stamp_color(self):
		if self.stamp_date_color and not HEX_COLOR.match(self.stamp_date_color):
			frappe.throw(_("Stamp Date Color must be a hex colour such as #D32F2F."))

	def _validate_stamp_date_format(self):
		if not self.stamp_date_format:
			return
		directives = re.findall(r"%(.)", self.stamp_date_format)
		if any(token not in STRFTIME_DIRECTIVES for token in directives):
			frappe.throw(_("Stamp Date Format is not a valid strftime pattern."))
		try:
			now_datetime().strftime(self.stamp_date_format)
		except ValueError:
			frappe.throw(_("Stamp Date Format is not a valid strftime pattern."))
