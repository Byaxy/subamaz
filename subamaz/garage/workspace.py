import frappe

DEPRECATED_REPORTS = (
	"Stock Count Variance",
	"Slow Moving Parts",
	"Stock Transfers",
	"Revenue by Month",
	"Payment Summary",
	"Outstanding Receivables",
	"Customer Statement Summary",
)

REPORTS = (
	"Garage WIP Aging",
	"Job Profitability",
	"Parts Consumption",
	"Technician Utilization & Efficiency",
	"Repeat Repairs & Warranty",
)

QUEUES = {
	"Today's Check-ins": [["Project", "garage_stage", "=", "Received"]],
	"My Assigned Repairs": [["Project", "garage_stage", "in", ["Approved", "In Repair"]]],
	"Awaiting Customer Approval": [["Project", "garage_stage", "=", "Quoted"]],
	"Waiting for Parts": [["Project", "waiting_parts", "=", 1]],
	"Awaiting QC": [["Project", "garage_stage", "=", "Quality Check"]],
	"Ready for Billing": [
		["Project", "garage_stage", "=", "Ready"],
		["Project", "job_outcome", "!=", "Stopped"],
	],
	"Ready for Handover": [["Project", "garage_stage", "=", "Ready"]],
	"Warranty and Comebacks": [["Project", "visit_type", "in", ["Rework", "Warranty"]]],
}

TASK_QUEUES = {
	"Unassigned Garage Tasks": (
		"Task",
		[
			["Task", "garage_task", "=", 1],
			["Task", "garage_primary_technician", "is", "not set"],
		],
	),
	"Pending Review Tasks": (
		"Task",
		[
			["Task", "garage_task", "=", 1],
			["Task", "status", "=", "Pending Review"],
		],
	),
	"Open Garage Tasks": (
		"Task",
		[
			["Task", "garage_task", "=", 1],
			["Task", "status", "in", ["Open", "Working"]],
		],
	),
}

AFTERCARE_QUEUES = {
	"Services Due": ("Garage Vehicle", [["Garage Vehicle", "next_service_date", "is", "set"]]),
	"Deferred Work Follow-Up": (
		"Garage Deferred Repair",
		[["Garage Deferred Repair", "status", "=", "Open"]],
	),
}

CARDS = (
	("Active Garage Jobs", "Count", None, '[["Project","garage_vehicle","is","set"],["Project","status","=","Open"]]'),
	("Awaiting Approval", "Count", None, '[["Project","garage_stage","=","Quoted"]]'),
	("Waiting for Parts", "Count", None, '[["Project","waiting_parts","=","1"]]'),
	("Awaiting QC", "Count", None, '[["Project","garage_stage","=","Quality Check"]]'),
	("Ready for Billing", "Count", None, '[["Project","garage_stage","=","Ready"]]'),
	("Ready for Handover", "Count", None, '[["Project","garage_stage","=","Ready"]]'),
	("Outstanding Amount", "Sum", "outstanding_amount", '[["Sales Invoice","docstatus","=","1"],["Sales Invoice","outstanding_amount",">","0"]]'),
)


def ensure():
	_remove_deprecated_reports()
	_ensure_number_cards()
	_ensure_queues()
	_update_workspace()
	_update_sidebar()


def _remove_deprecated_reports():
	for name in DEPRECATED_REPORTS:
		if frappe.db.exists("Report", name):
			frappe.delete_doc("Report", name, ignore_permissions=True, force=True)


def _ensure_number_cards():
	if frappe.db.exists("Number Card", "Revenue This Month"):
		frappe.db.set_value(
			"Number Card",
			"Revenue This Month",
			"filters_json",
			'[["Sales Invoice","docstatus","=","1"],'
			'["Sales Invoice","posting_date","Timespan","this month"]]',
		)
	for label, function, field, filters in CARDS:
		if frappe.db.exists("Number Card", label):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Number Card",
				"label": label,
				"module": "Subamaz",
				"is_standard": 1,
				"is_public": 1,
				"type": "Document Type",
				"document_type": "Project" if label != "Outstanding Amount" else "Sales Invoice",
				"function": function,
				"aggregate_function_based_on": field,
				"filters_json": filters,
			}
		)
		doc.insert(ignore_permissions=True)


def _ensure_queues():
	queues = {
		name: ("Project", filters) for name, filters in QUEUES.items()
	}
	queues.update(AFTERCARE_QUEUES)
	queues.update(TASK_QUEUES)
	for name, (reference_doctype, filters) in queues.items():
		existing = frappe.db.get_value(
			"List Filter",
			{"filter_name": name, "reference_doctype": reference_doctype},
			"name",
		)
		if existing:
			frappe.db.set_value(
				"List Filter",
				existing,
				{"is_standard": 0, "filters": frappe.as_json(filters)},
			)
			continue
		frappe.get_doc(
			{
				"doctype": "List Filter",
				"filter_name": name,
				"reference_doctype": reference_doctype,
				"is_standard": 0,
				"module": "Subamaz",
				"filters": frappe.as_json(filters),
			}
		).insert(ignore_permissions=True)


def _update_workspace():
	if not frappe.db.exists("Workspace", "Garage"):
		return
	ws = frappe.get_doc("Workspace", "Garage")
	ws.set(
		"number_cards",
		[{"label": label, "number_card_name": label} for label, *_ in CARDS],
	)
	_ensure_shortcut(
		ws,
		{
			"type": "DocType",
			"link_to": "Project",
			"label": "Garage Jobs",
			"doc_view": "Kanban",
			"kanban_board": "Garage Jobs",
		},
	)
	_ensure_shortcut(
		ws, {"type": "DocType", "link_to": "Project", "label": "Garage Jobs List"}
	)
	_ensure_shortcut(
		ws,
		{
			"type": "DocType",
			"link_to": "Task",
			"label": "Garage Tasks",
			"doc_view": "Kanban",
			"kanban_board": "Garage Tasks",
		},
	)
	for row in list(ws.links):
		if row.link_to in DEPRECATED_REPORTS:
			ws.remove(row)
	existing = {row.link_to for row in ws.links}
	for report in REPORTS:
		if report in existing:
			continue
		ws.append(
			"links",
			{
				"type": "Link",
				"link_type": "Report",
				"link_to": report,
				"label": report,
				"is_query_report": 1,
				"onboard": 0,
				"hidden": 0,
			},
		)
	for doctype in ("Garage Deferred Repair", "Garage Vehicle", "Task"):
		if doctype in existing:
			continue
		ws.append(
			"links",
			{
				"type": "Link",
				"link_type": "DocType",
				"link_to": doctype,
				"label": doctype,
				"onboard": 0,
				"hidden": 0,
			},
		)
	ws.flags.ignore_permissions = True
	ws.flags.ignore_links = True
	ws.save()


def _ensure_shortcut(ws, spec):
	if any(row.label == spec["label"] for row in ws.shortcuts):
		return
	ws.append("shortcuts", spec)


def _update_sidebar():
	if not frappe.db.exists("Sidebar", "Garage"):
		return
	doc = frappe.get_doc("Sidebar", "Garage")
	for row in list(doc.items):
		if row.link_type == "Report" and row.link_to in DEPRECATED_REPORTS:
			doc.remove(row)
	existing = {row.link_to for row in doc.items if row.link_type == "Report"}
	for report in REPORTS:
		if report in existing:
			continue
		doc.append(
			"items",
			{
				"type": "Link",
				"label": report,
				"link_type": "Report",
				"link_to": report,
				"child": 1,
				"indent": 0,
				"collapsible": 1,
				"keep_closed": 0,
				"show_arrow": 0,
			},
		)
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = True
	doc.save()
