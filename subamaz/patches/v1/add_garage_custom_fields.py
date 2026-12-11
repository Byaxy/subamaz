import frappe

MODULE = "Subamaz"


def execute():
	for dt, specs in FIELDS.items():
		for spec in specs:
			_ensure_custom_field(dt, spec)


SYNC_KEYS = (
	"options",
	"default",
	"reqd",
	"read_only",
	"no_copy",
	"allow_on_submit",
	"hidden",
	"in_list_view",
	"in_standard_filter",
	"search_index",
	"description",
	"depends_on",
)


def _ensure_custom_field(dt, spec):
	name = f"{dt}-{spec['fieldname']}"
	if frappe.db.exists("Custom Field", name):
		_sync_existing(frappe.get_doc("Custom Field", name), spec)
		return
	doc = {
		"doctype": "Custom Field",
		"dt": dt,
		"module": MODULE,
		"label": spec.get("label", spec["fieldname"].replace("_", " ").title()),
		"fieldname": spec["fieldname"],
		"fieldtype": spec["fieldtype"],
		"insert_after": spec.get("insert_after"),
	}
	for key in SYNC_KEYS:
		if key in spec:
			doc[key] = spec[key]
	frappe.get_doc(doc).insert(ignore_permissions=True)


def _sync_existing(existing, spec):
	changed = False
	for key in SYNC_KEYS:
		if key in spec and existing.get(key) != spec[key]:
			existing.set(key, spec[key])
			changed = True
	if changed:
		existing.save(ignore_permissions=True)


FIELDS = {
	"Project": [
		{"fieldname": "garage_tab", "fieldtype": "Tab Break", "label": "Garage Job", "insert_after": "cost_center"},
		{"fieldname": "garage_intake_section", "fieldtype": "Section Break", "label": "Intake", "insert_after": "garage_tab"},
		{"fieldname": "garage_vehicle", "fieldtype": "Link", "label": "Vehicle", "options": "Garage Vehicle", "reqd": 0, "insert_after": "garage_intake_section"},
		{"fieldname": "garage_stage", "fieldtype": "Select", "label": "Stage", "options": "Received\nCheck-up\nQuoted\nApproved\nIn Repair\nQuality Check\nReady\nDelivered\nDeclined\nCancelled", "read_only": 1, "default": "Received", "in_list_view": 1, "in_standard_filter": 1, "insert_after": "garage_vehicle"},
		{"fieldname": "visit_type", "fieldtype": "Select", "label": "Visit Type", "options": "New Repair\nRework\nWarranty", "default": "New Repair", "insert_after": "garage_stage"},
		{"fieldname": "rework_of", "fieldtype": "Link", "label": "Rework Of", "options": "Project", "insert_after": "visit_type"},
		{"fieldname": "brought_by", "fieldtype": "Data", "label": "Brought By", "insert_after": "rework_of"},
		{"fieldname": "garage_intake_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "brought_by"},
		{"fieldname": "received_on", "fieldtype": "Datetime", "label": "Received On", "insert_after": "garage_intake_col_1"},
		{"fieldname": "odometer_in", "fieldtype": "Int", "label": "Odometer In (km)", "insert_after": "received_on"},
		{"fieldname": "fuel_level", "fieldtype": "Select", "label": "Fuel Level", "options": "Empty\n1/4\n1/2\n3/4\nFull", "insert_after": "odometer_in"},
		{"fieldname": "waiting_parts", "fieldtype": "Check", "label": "Waiting For Parts", "insert_after": "fuel_level"},
		{"fieldname": "brought_by_phone", "fieldtype": "Data", "label": "Brought By Phone", "options": "Phone", "insert_after": "waiting_parts"},
		{"fieldname": "garage_intake_notes_section", "fieldtype": "Section Break", "label": "Customer Notes", "insert_after": "brought_by_phone"},
		{"fieldname": "customer_complaint", "fieldtype": "Small Text", "label": "Customer Instructions", "insert_after": "garage_intake_notes_section"},
		{"fieldname": "items_left_in_car", "fieldtype": "Small Text", "label": "Items Left In Car", "insert_after": "customer_complaint"},
		{"fieldname": "photos", "fieldtype": "Table", "label": "Photos", "options": "Garage Photo", "insert_after": "items_left_in_car"},
		{"fieldname": "garage_checkup_section", "fieldtype": "Section Break", "label": "Check-up", "insert_after": "photos"},
		{"fieldname": "test_drive_done", "fieldtype": "Check", "label": "Test Drive Done", "insert_after": "garage_checkup_section"},
		{"fieldname": "inspection_done", "fieldtype": "Check", "label": "Inspection Done", "insert_after": "test_drive_done"},
		{"fieldname": "computer_diagnosis_done", "fieldtype": "Check", "label": "Computer Diagnosis Done", "insert_after": "inspection_done"},
		{"fieldname": "garage_checkup_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "computer_diagnosis_done"},
		{"fieldname": "scan_report", "fieldtype": "Attach", "label": "Scan Report", "insert_after": "garage_checkup_col_1"},
		{"fieldname": "garage_diagnosis_section", "fieldtype": "Section Break", "label": "Diagnosis", "insert_after": "scan_report"},
		{"fieldname": "findings", "fieldtype": "Table", "label": "Findings", "options": "Garage Finding", "insert_after": "garage_diagnosis_section"},
		{"fieldname": "diagnosis_summary", "fieldtype": "Text", "label": "Diagnosis Summary", "insert_after": "findings"},
		{"fieldname": "garage_workshop_section", "fieldtype": "Section Break", "label": "Workshop", "insert_after": "diagnosis_summary"},
		{"fieldname": "technician", "fieldtype": "Link", "label": "Technician", "options": "Employee", "insert_after": "garage_workshop_section"},
		{"fieldname": "work_started_on", "fieldtype": "Datetime", "label": "Work Started On", "insert_after": "technician"},
		{"fieldname": "garage_workshop_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "work_started_on"},
		{"fieldname": "qc_result", "fieldtype": "Select", "label": "QC Result", "options": "Pending\nPassed\nFailed", "default": "Pending", "read_only": 1, "insert_after": "garage_workshop_col_1"},
		{"fieldname": "qc_by", "fieldtype": "Link", "label": "QC By", "options": "User", "read_only": 1, "insert_after": "qc_result"},
		{"fieldname": "qc_on", "fieldtype": "Datetime", "label": "QC On", "read_only": 1, "insert_after": "qc_by"},
		{"fieldname": "garage_work_items_section", "fieldtype": "Section Break", "label": "Work Items", "insert_after": "qc_on"},
		{"fieldname": "work_items", "fieldtype": "Table", "label": "Work Items", "options": "Garage Work Item", "insert_after": "garage_work_items_section"},
		{"fieldname": "work_done", "fieldtype": "Text", "label": "Work Done", "insert_after": "work_items"},
		{"fieldname": "qc_notes", "fieldtype": "Small Text", "label": "QC Notes", "insert_after": "work_done"},
		{"fieldname": "garage_handover_section", "fieldtype": "Section Break", "label": "Handover", "insert_after": "qc_notes"},
		{"fieldname": "delivered_on", "fieldtype": "Datetime", "label": "Delivered On", "insert_after": "garage_handover_section"},
		{"fieldname": "delivered_to", "fieldtype": "Data", "label": "Delivered To", "insert_after": "delivered_on"},
		{"fieldname": "odometer_out", "fieldtype": "Int", "label": "Odometer Out (km)", "insert_after": "delivered_to"},
		{"fieldname": "job_outcome", "fieldtype": "Select", "label": "Job Outcome", "options": "Repaired\nDeclined\nWarranty\nStopped", "insert_after": "odometer_out"},
		{"fieldname": "warranty_days", "fieldtype": "Int", "label": "Warranty (days)", "insert_after": "job_outcome"},
		{"fieldname": "garage_handover_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "warranty_days"},
		{"fieldname": "next_service_date", "fieldtype": "Date", "label": "Next Service Date", "insert_after": "garage_handover_col_1"},
		{"fieldname": "next_service_km", "fieldtype": "Int", "label": "Next Service (km)", "insert_after": "next_service_date"},
		{"fieldname": "warranty_until", "fieldtype": "Date", "label": "Warranty Until", "read_only": 1, "insert_after": "next_service_km"},
		{"fieldname": "customer_signature", "fieldtype": "Signature", "label": "Customer Signature", "insert_after": "warranty_until"},
		{"fieldname": "garage_release_section", "fieldtype": "Section Break", "label": "Release", "insert_after": "customer_signature"},
		{"fieldname": "fee_waived", "fieldtype": "Check", "label": "Fee Waived", "insert_after": "garage_release_section"},
		{"fieldname": "release_on_credit", "fieldtype": "Check", "label": "Release On Credit", "insert_after": "fee_waived"},
		{"fieldname": "garage_release_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "release_on_credit"},
		{"fieldname": "released_by", "fieldtype": "Link", "label": "Released By", "options": "User", "insert_after": "garage_release_col_1"},
		{"fieldname": "garage_release_notes_section", "fieldtype": "Section Break", "label": "Warranty & Release Notes", "insert_after": "released_by"},
		{"fieldname": "warranty_note", "fieldtype": "Small Text", "label": "Warranty Note", "insert_after": "garage_release_notes_section"},
		{"fieldname": "fee_waived_reason", "fieldtype": "Small Text", "label": "Fee Waived Reason", "insert_after": "warranty_note"},
		{"fieldname": "release_reason", "fieldtype": "Small Text", "label": "Release Reason", "insert_after": "fee_waived_reason"},
		{"fieldname": "garage_summary_section", "fieldtype": "Section Break", "label": "Job Summary", "insert_after": "release_reason"},
		{"fieldname": "is_backfilled", "fieldtype": "Check", "label": "Backfilled", "read_only": 1, "insert_after": "garage_summary_section"},
		{"fieldname": "payment_status", "fieldtype": "Select", "label": "Payment Status", "options": "Unpaid\nPartly Paid\nPaid", "read_only": 1, "insert_after": "is_backfilled"},
		{"fieldname": "job_closed", "fieldtype": "Check", "label": "Job Closed", "read_only": 1, "insert_after": "payment_status"},
		{"fieldname": "garage_summary_col_1", "fieldtype": "Column Break", "label": "", "insert_after": "job_closed"},
		{"fieldname": "total_outstanding_amount", "fieldtype": "Currency", "label": "Total Outstanding", "read_only": 1, "insert_after": "garage_summary_col_1"},
		{"fieldname": "other_direct_cost", "fieldtype": "Currency", "label": "Other Direct Cost", "read_only": 1, "insert_after": "total_outstanding_amount"},
		{"fieldname": "job_profit", "fieldtype": "Currency", "label": "Job Profit", "read_only": 1, "insert_after": "other_direct_cost"},
		{"fieldname": "garage_summary_note_section", "fieldtype": "Section Break", "label": "Backfill", "insert_after": "job_profit"},
		{"fieldname": "backfill_note", "fieldtype": "Small Text", "label": "Backfill Note", "read_only": 1, "insert_after": "garage_summary_note_section"},
	],
	"Quotation": [
		{"fieldname": "garage_section", "fieldtype": "Section Break", "label": "Garage Job", "insert_after": "amended_from"},
		{"fieldname": "garage_vehicle", "fieldtype": "Link", "label": "Vehicle", "options": "Garage Vehicle", "no_copy": 0, "insert_after": "garage_section"},
		{"fieldname": "project", "fieldtype": "Link", "label": "Project", "options": "Project", "allow_on_submit": 1, "no_copy": 0, "insert_after": "garage_vehicle"},
		{"fieldname": "garage_billing_type", "fieldtype": "Select", "label": "Billing Type", "options": "Repair\nCheck-up Fee\nExtra Work\nWarranty", "default": "Repair", "insert_after": "project"},
		{"fieldname": "garage_column_break_1", "fieldtype": "Column Break", "label": "", "insert_after": "garage_billing_type"},
		{"fieldname": "approval_method", "fieldtype": "Select", "label": "Approval Method", "options": "In Person\nPhone\nWhatsApp\nEmail\nSMS", "allow_on_submit": 1, "insert_after": "garage_column_break_1"},
		{"fieldname": "approved_by_name", "fieldtype": "Data", "label": "Approved By", "allow_on_submit": 1, "insert_after": "approval_method"},
		{"fieldname": "approved_on", "fieldtype": "Datetime", "label": "Approved On", "allow_on_submit": 1, "insert_after": "approved_by_name"},
		{"fieldname": "garage_column_break_2", "fieldtype": "Column Break", "label": "", "insert_after": "approved_on"},
		{"fieldname": "consent_attachment", "fieldtype": "Attach", "label": "Consent Attachment", "insert_after": "garage_column_break_2"},
		{"fieldname": "approval_notes", "fieldtype": "Small Text", "label": "Approval Notes", "insert_after": "consent_attachment"},
	],
	"Sales Order": [
		{"fieldname": "garage_billing_type", "fieldtype": "Select", "label": "Billing Type", "options": "Repair\nCheck-up Fee\nExtra Work\nWarranty", "default": "Repair", "insert_after": "garage_vehicle"},
	],
	"Sales Invoice": [
		{"fieldname": "garage_billing_type", "fieldtype": "Select", "label": "Billing Type", "options": "Repair\nCheck-up Fee\nExtra Work\nWarranty", "default": "Repair", "insert_after": "garage_vehicle"},
		{"fieldname": "is_checkup_fee", "fieldtype": "Check", "label": "Is Check-up Fee", "insert_after": "garage_billing_type"},
	],
	"Expense": [
		{"fieldname": "project", "fieldtype": "Link", "label": "Garage Job", "options": "Project", "insert_after": "cost_center"},
	],
}
