import frappe

from subamaz.patches.v1 import (
	add_garage_custom_fields,
	add_garage_permissions,
	seed_garage_masters,
)
from subamaz.testing import SubamazTestCase


class TestGarageSchema(SubamazTestCase):
	def test_project_fields(self):
		meta = frappe.get_meta("Project")
		self.assertEqual(meta.get_field("garage_vehicle").options, "Garage Vehicle")
		# Not globally mandatory (other ERPNext projects exist); the controller requires it
		# for garage jobs.
		self.assertFalse(meta.get_field("garage_vehicle").reqd)
		self.assertTrue(meta.get_field("garage_stage").read_only)
		self.assertIn("In Repair", meta.get_field("garage_stage").options.split("\n"))
		self.assertEqual(meta.get_field("qc_result").default, "Pending")
		self.assertIn("Stopped", meta.get_field("job_outcome").options.split("\n"))
		for read_only in (
			"warranty_until",
			"payment_status",
			"total_outstanding_amount",
			"job_closed",
			"other_direct_cost",
			"job_profit",
		):
			self.assertTrue(meta.get_field(read_only).read_only, read_only)

	def test_quotation_project_copies_on_submit(self):
		meta = frappe.get_meta("Quotation")
		field = meta.get_field("project")
		self.assertEqual(field.fieldtype, "Link")
		self.assertEqual(field.options, "Project")
		self.assertFalse(field.no_copy)
		self.assertTrue(field.allow_on_submit)

	def test_project_garage_tab_layout(self):
		meta = frappe.get_meta("Project")
		order = [
			field.fieldname
			for field in meta.fields
			if field.fieldname
			not in (
				"promise_date",
				"stage_changed_on",
				"garage_technicians",
				"garage_tasks_html",
			)
		]
		start = order.index("garage_tab")
		next_tab = next(
			i
			for i, fieldname in enumerate(order)
			if i > start and meta.get_field(fieldname).fieldtype == "Tab Break"
		)
		expected = [
			"garage_tab",
			"garage_intake_section",
			"garage_vehicle",
			"garage_stage",
			"visit_type",
			"rework_of",
			"brought_by",
			"garage_intake_col_1",
			"received_on",
			"odometer_in",
			"fuel_level",
			"waiting_parts",
			"brought_by_phone",
			"garage_intake_notes_section",
			"customer_complaint",
			"items_left_in_car",
			"photos",
			"garage_checkup_section",
			"test_drive_done",
			"inspection_done",
			"computer_diagnosis_done",
			"garage_checkup_col_1",
			"scan_report",
			"garage_diagnosis_section",
			"findings",
			"diagnosis_summary",
			"garage_workshop_section",
			"technician",
			"work_started_on",
			"garage_workshop_col_1",
			"qc_result",
			"qc_by",
			"qc_on",
			"garage_work_items_section",
			"work_items",
			"work_done",
			"qc_notes",
			"garage_handover_section",
			"delivered_on",
			"delivered_to",
			"odometer_out",
			"job_outcome",
			"warranty_days",
			"garage_handover_col_1",
			"next_service_date",
			"next_service_km",
			"warranty_until",
			"warranty_claim",
			"garage_release_section",
			"fee_waived",
			"release_on_credit",
			"garage_release_col_1",
			"released_by",
			"garage_release_notes_section",
			"warranty_note",
			"fee_waived_reason",
			"release_reason",
			"garage_credit_releases",
			"garage_summary_section",
			"is_backfilled",
			"payment_status",
			"job_closed",
			"garage_summary_col_1",
			"total_outstanding_amount",
			"other_direct_cost",
			"job_profit",
			"garage_summary_note_section",
			"backfill_note",
		]
		self.assertEqual(order[start:next_tab], expected)
		self.assertEqual(meta.get_field("garage_tab").fieldtype, "Tab Break")
		self.assertEqual(meta.get_field("garage_tab").label, "Garage Job")

	def test_quotation_garage_layout(self):
		meta = frappe.get_meta("Quotation")
		order = [field.fieldname for field in meta.fields]
		expected = [
			"amended_from",
			"garage_section",
			"garage_vehicle",
			"project",
			"garage_billing_type",
			"garage_column_break_1",
			"approval_method",
			"approved_by_name",
			"approved_on",
			"garage_column_break_2",
			"consent_attachment",
			"approval_notes",
		]
		start = order.index("amended_from")
		self.assertEqual(order[start : start + len(expected)], expected)
		self.assertEqual(meta.get_field("garage_section").fieldtype, "Section Break")
		self.assertEqual(meta.get_field("garage_section").label, "Garage Job")
		self.assertEqual(meta.get_field("garage_column_break_1").fieldtype, "Column Break")
		self.assertEqual(meta.get_field("garage_column_break_2").fieldtype, "Column Break")

	def test_sales_invoice_checkup_flag(self):
		self.assertTrue(frappe.get_meta("Sales Invoice").has_field("is_checkup_fee"))

	def test_expense_project_field(self):
		field = frappe.get_meta("Expense").get_field("project")
		self.assertEqual(field.fieldtype, "Link")
		self.assertEqual(field.options, "Project")

	def test_masters_exist(self):
		self.assertTrue(frappe.db.exists("Project Type", "Vehicle Repair"))
		for code in ("Check-up Fee", "Job Part", "Labour", "Outsourced Work"):
			self.assertTrue(frappe.db.exists("Item", code), code)
		for reason in ("Price", "Delay", "Went Elsewhere", "Not Needed", "Other"):
			self.assertTrue(
				frappe.db.exists("Quotation Lost Reason", {"order_lost_reason": reason}), reason
			)

	def test_naming_series(self):
		value = frappe.db.get_value(
			"Property Setter",
			{"doc_type": "Project", "field_name": "naming_series", "property": "options"},
			"value",
		)
		self.assertIn("JOB-.YYYY.-.####", value.split("\n"))

	def test_expired_quotation_orders_enabled(self):
		self.assertEqual(
			frappe.db.get_single_value(
				"Selling Settings", "allow_sales_order_creation_for_expired_quotation"
			),
			1,
		)

	def test_patches_are_idempotent(self):
		before = _garage_snapshot()
		add_garage_custom_fields.execute()
		seed_garage_masters.execute()
		add_garage_permissions.execute()
		self.assertEqual(before, _garage_snapshot())


def _garage_snapshot():
	return {
		"custom_fields": frappe.db.count("Custom Field", {"module": "Subamaz"}),
		"items": frappe.db.count(
			"Item", {"name": ("in", ["Check-up Fee", "Job Part", "Labour", "Outsourced Work"])}
		),
		"lost_reasons": frappe.db.count("Quotation Lost Reason"),
		"property_setters": frappe.db.count(
			"Property Setter", {"doc_type": "Project", "field_name": "naming_series"}
		),
		"car_perms": frappe.db.count(
			"Custom DocPerm",
			{"parent": "Project", "role": ("like", "Garage %"), "permlevel": 0},
		),
	}
