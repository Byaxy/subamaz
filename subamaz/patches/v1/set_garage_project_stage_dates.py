import frappe

from subamaz.patches.v1.add_garage_custom_fields import FIELDS, _ensure_custom_field

DATE_FIELDS = ("promise_date", "stage_changed_on")


def execute():
	"""Backfill the stage-entry timestamp for existing garage Projects."""
	for fieldname in DATE_FIELDS:
		spec = next(
			(item for item in FIELDS.get("Project", []) if item["fieldname"] == fieldname),
			None,
		)
		if spec:
			_ensure_custom_field("Project", spec)
	if not frappe.get_meta("Project").has_field("stage_changed_on"):
		return
	frappe.db.sql(
		"""
		UPDATE `tabProject`
		SET stage_changed_on = COALESCE(received_on, modified)
		WHERE garage_vehicle IS NOT NULL AND garage_vehicle <> ''
		  AND (stage_changed_on IS NULL)
		"""
	)
	frappe.clear_cache(doctype="Project")
