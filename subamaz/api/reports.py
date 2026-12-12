# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate

# ---------------------------------------------------------------------------
# run_report — thin wrapper over Report / in-code registry
# ---------------------------------------------------------------------------

# In-code registry for the garage reports. Column definitions are minimal but
# valid for desk and for api callers. Each handler returns (columns, data).
REPORT_REGISTRY = {}

REPORT_ROLES = ("Garage Manager", "Garage Accountant", "System Manager")
DEPRECATED_REPORTS = {
	"Stock Count Variance",
	"Slow Moving Parts",
	"Stock Transfers",
	"Revenue by Month",
	"Payment Summary",
	"Outstanding Receivables",
	"Customer Statement Summary",
}
ALLOWED_FILTERS = {
	"company",
	"from_date",
	"to_date",
	"days",
	"customer",
	"warehouse",
	"item",
	"technician",
	"stage",
	"start",
	"limit_page_length",
}
MAX_RANGE_DAYS = 366
DEFAULT_PAGE_LENGTH = 200
MAX_PAGE_LENGTH = 500


def _register(name, ref_doctype, handler, columns):
	REPORT_REGISTRY[name] = {"ref_doctype": ref_doctype, "columns": columns, "handler": handler}


def ensure_garage_reports():
	"""Idempotently create the garage Report docs (is_standard=1, module Subamaz)."""
	if not frappe.db.exists("DocType", "Report"):
		return
	for name in DEPRECATED_REPORTS:
		if frappe.db.exists("Report", name):
			frappe.db.set_value("Report", name, "disabled", 1)
	for name, info in REPORT_REGISTRY.items():
		if frappe.db.exists("Report", name):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Report",
				"report_name": name,
				"ref_doctype": info["ref_doctype"],
				"module": "Subamaz",
				"is_standard": "Yes",
				"report_type": "Script Report",
				"prepared_report": 0,
				"disabled": 0,
			}
		)
		try:
			doc.insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(title="ensure_garage_reports failed", message=frappe.get_traceback())


def ensure_garage_workspace():
	"""Minimal Desk fallback Workspace + Number Cards + Dashboard Chart."""
	if not frappe.db.exists("DocType", "Workspace"):
		return
	# Number Cards
	cards = [
		{
			"label": "Outstanding Invoices",
			"name": "Outstanding Invoices",
			"document_type": "Sales Invoice",
			"function": "Count",
			"filters_json": '[["Sales Invoice","outstanding_amount",">","0"],["Sales Invoice","docstatus","=","1"]]',
			"is_standard": 1,
			"is_public": 1,
		},
		{
			"label": "Revenue This Month",
			"name": "Revenue This Month",
			"document_type": "Sales Invoice",
			"function": "Sum",
			"aggregate_function_based_on": "grand_total",
			"filters_json": '[["Sales Invoice","docstatus","=","1"]]',
			"is_standard": 1,
			"is_public": 1,
		},
	]
	for c in cards:
		if not frappe.db.exists("Number Card", c["name"]):
			try:
				doc = frappe.get_doc({"doctype": "Number Card", "module": "Subamaz", "type": "Document Type", **c})
				doc.insert(ignore_permissions=True)
			except Exception:
				pass
	# Dashboard Chart
	if not frappe.db.exists("Dashboard Chart", "Revenue Trend"):
		try:
			doc = frappe.get_doc(
				{
					"doctype": "Dashboard Chart",
					"chart_name": "Revenue Trend",
					"module": "Subamaz",
					"is_standard": 1,
					"is_public": 1,
					"chart_type": "Sum",
					"document_type": "Sales Invoice",
					"source": "",
					"based_on": "posting_date",
					"value_based_on": "grand_total",
					"group_by_type": "Count",
					"time_interval": "Monthly",
					"timespan": "Last Year",
					"type": "Line",
					"timeseries": 1,
					"filters_json": '[["Sales Invoice","docstatus","=","1"]]',
				}
			)
			doc.insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(title="ensure_garage_workspace chart failed", message=frappe.get_traceback())
	# Workspace
	if not frappe.db.exists("Workspace", "Garage Overview"):
		try:
			content = '[{"id":"head","type":"header","data":{"text":"Garage Overview","col":12}}]'
			doc = frappe.get_doc(
				{
					"doctype": "Workspace",
					"label": "Garage Overview",
					"title": "Garage Overview",
					"module": "Subamaz",
					"is_standard": 1,
					"public": 1,
					"content": content,
					"number_cards": [
						{"label": c["label"], "number_card_name": c["name"]}
						for c in cards
						if frappe.db.exists("Number Card", c["name"])
					],
					"charts": [{"label": "Revenue Trend", "chart_name": "Revenue Trend"}]
					if frappe.db.exists("Dashboard Chart", "Revenue Trend")
					else [],
					"links": [
						{"label": "Garage Vehicle", "type": "Link", "link_type": "DocType", "link_to": "Garage Vehicle", "onboard": 0},
						{"label": "Project", "type": "Link", "link_type": "DocType", "link_to": "Project", "onboard": 0},
						{"label": "Reports", "type": "Link", "link_type": "Report", "link_to": "Job Profitability", "onboard": 0},
					],
					"shortcuts": [],
					"sequence_id": 7,
					"for_user": "",
				}
			)
			doc.insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(title="ensure_garage_workspace failed", message=frappe.get_traceback())


def _col(label, fieldname, fieldtype="Data", width=120, options=None):
	c = {"label": label, "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		c["options"] = options
	return c


# Handlers — each queries garage/ERPNext tables directly. Keep SQL portable (MariaDB).


def _report_slow_moving(filters):
	days = int(filters.get("days") or 90)
	cutoff = add_days(nowdate(), -days)
	rows = frappe.db.sql(
		"""
		SELECT i.item_code as item, i.item_name, COALESCE(ABS(SUM(sle.actual_qty)),0) as consumed
		FROM `tabItem` i
		LEFT JOIN `tabStock Ledger Entry` sle ON sle.item_code=i.item_code
		  AND sle.is_cancelled=0 AND sle.actual_qty<0 AND sle.posting_date>=%(cutoff)s
		  AND sle.company=%(company)s
		WHERE i.is_stock_item=1 AND i.disabled=0
		GROUP BY i.item_code, i.item_name
		HAVING consumed=0 OR consumed < 2
		ORDER BY consumed ASC
		LIMIT 200
		""",
		{"cutoff": cutoff, "company": filters.get("company")},
		as_dict=True,
	)
	cols = [_col("Item", "item", "Link", 140, "Item"), _col("Item Name", "item_name", "Data", 200), _col("Consumed", "consumed", "Float", 90)]
	return cols, rows

def _report_stock_transfers(filters):
	from_date = filters.get("from_date") or add_days(nowdate(), -30)
	to_date = filters.get("to_date") or nowdate()
	rows = frappe.db.sql(
		"""
		SELECT name, posting_date, from_warehouse, to_warehouse, stock_entry_type
		FROM `tabStock Entry`
		WHERE docstatus=1 AND purpose='Material Transfer'
		  AND company=%(company)s
		  AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY posting_date DESC
		""",
		{"from_date": from_date, "to_date": to_date, "company": filters.get("company")},
		as_dict=True,
	)
	cols = [_col("Stock Entry", "name", "Link", 140, "Stock Entry"), _col("Posting Date", "posting_date", "Date", 110), _col("From", "from_warehouse", "Link", 120, "Warehouse"), _col("To", "to_warehouse", "Link", 120, "Warehouse")]
	return cols, rows


def _report_revenue_by_month(filters):
	from_date = filters.get("from_date") or add_days(nowdate(), -365)
	to_date = filters.get("to_date") or nowdate()
	rows = frappe.db.sql(
		"""
		SELECT DATE_FORMAT(posting_date,'%%Y-%%m') as month, COUNT(*) as invoices, SUM(base_grand_total) as revenue
		FROM `tabSales Invoice`
		WHERE docstatus=1 AND company=%(company)s
		  AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY month ORDER BY month
		""",
		{"from_date": from_date, "to_date": to_date, "company": filters.get("company")},
		as_dict=True,
	)
	cols = [_col("Month", "month", "Data", 100), _col("Invoices", "invoices", "Int", 80), _col("Revenue", "revenue", "Currency", 120)]
	return cols, rows


def _report_payment_summary(filters):
	from_date = filters.get("from_date") or add_days(nowdate(), -30)
	to_date = filters.get("to_date") or nowdate()
	rows = frappe.db.sql(
		"""
		SELECT payment_type as type, mode_of_payment as mode, COUNT(*) as count,
		       SUM(base_paid_amount) as total
		FROM `tabPayment Entry`
		WHERE docstatus=1 AND company=%(company)s
		  AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY payment_type, mode_of_payment
		ORDER BY payment_type, total DESC
		""",
		{"from_date": from_date, "to_date": to_date, "company": filters.get("company")},
		as_dict=True,
	)
	cols = [
		_col("Type", "type", "Data", 130),
		_col("Mode", "mode", "Link", 120, "Mode of Payment"),
		_col("Count", "count", "Int", 80),
		_col("Total", "total", "Currency", 120),
	]
	return cols, rows


def _report_outstanding(filters):
	rows = frappe.db.sql(
		"""
		SELECT name as invoice, customer, due_date,
		       outstanding_amount * conversion_rate as outstanding_amount, posting_date
		FROM `tabSales Invoice`
		WHERE docstatus=1 AND company=%(company)s AND outstanding_amount>0
		ORDER BY due_date
		""",
		{"company": filters.get("company")},
		as_dict=True,
	)
	cols = [_col("Invoice", "invoice", "Link", 140, "Sales Invoice"), _col("Customer", "customer", "Link", 140, "Customer"), _col("Due Date", "due_date", "Date", 110), _col("Outstanding", "outstanding_amount", "Currency", 120)]
	return cols, rows


def _report_customer_statement(filters):
	rows = frappe.db.sql(
		"""
		SELECT customer, COUNT(*) as invoices,
		       SUM(base_grand_total) as billed,
		       SUM(outstanding_amount * conversion_rate) as outstanding
		FROM `tabSales Invoice`
		WHERE docstatus=1 AND company=%(company)s
		GROUP BY customer
		ORDER BY outstanding DESC
		""",
		{"company": filters.get("company")},
		as_dict=True,
	)
	cols = [_col("Customer", "customer", "Link", 140, "Customer"), _col("Invoices", "invoices", "Int", 80), _col("Billed", "billed", "Currency", 120), _col("Outstanding", "outstanding", "Currency", 120)]
	return cols, rows


def _date_range(filters, default_days=365):
	from frappe.utils import add_days

	from_date = filters.get("from_date") or add_days(nowdate(), -default_days)
	to_date = filters.get("to_date") or nowdate()
	return from_date, to_date


def _report_wip_aging(filters):
	stage = filters.get("stage")
	clause = "AND p.garage_stage = %(stage)s" if stage else ""
	rows = frappe.db.sql(
		f"""
		SELECT p.name, p.project_name, p.garage_vehicle, p.garage_stage,
		       p.stage_changed_on, p.promise_date, p.technician, e.employee_name,
		       DATEDIFF(CURDATE(), COALESCE(p.promise_date, DATE(p.stage_changed_on))) AS days_late
		FROM `tabProject` p
		LEFT JOIN `tabEmployee` e ON e.name = p.technician
		WHERE p.garage_vehicle IS NOT NULL AND p.garage_vehicle <> ''
		  AND p.company = %(company)s
		  AND p.status NOT IN ('Completed', 'Cancelled')
		  {clause}
		ORDER BY days_late DESC
		""",
		{"company": filters.get("company"), "stage": stage},
		as_dict=True,
	)
	cols = [
		_col("Job", "name", "Link", 150, "Project"),
		_col("Vehicle", "garage_vehicle", "Link", 130, "Garage Vehicle"),
		_col("Stage", "garage_stage", "Data", 110),
		_col("Stage Since", "stage_changed_on", "Datetime", 150),
		_col("Promise Date", "promise_date", "Date", 110),
		_col("Technician", "employee_name", "Data", 140),
		_col("Days Late", "days_late", "Int", 90),
	]
	return cols, rows


def _report_job_profitability(filters):
	from_date, to_date = _date_range(filters)
	rows = frappe.db.sql(
		"""
		SELECT p.name, p.garage_vehicle, p.garage_stage,
		       p.total_billed_amount, p.total_purchase_cost,
		       p.total_consumed_material_cost, p.total_costing_amount,
		       p.other_direct_cost, p.gross_margin, p.job_profit
		FROM `tabProject` p
		WHERE p.garage_vehicle IS NOT NULL AND p.garage_vehicle <> ''
		  AND p.company = %(company)s
		  AND DATE(COALESCE(p.received_on, p.creation)) BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY p.job_profit DESC
		""",
		{"company": filters.get("company"), "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	cols = [
		_col("Job", "name", "Link", 150, "Project"),
		_col("Vehicle", "garage_vehicle", "Link", 130, "Garage Vehicle"),
		_col("Stage", "garage_stage", "Data", 110),
		_col("Billed", "total_billed_amount", "Currency", 120),
		_col("Purchases", "total_purchase_cost", "Currency", 120),
		_col("Material", "total_consumed_material_cost", "Currency", 120),
		_col("Labour", "total_costing_amount", "Currency", 120),
		_col("Direct Cost", "other_direct_cost", "Currency", 120),
		_col("Gross Margin", "gross_margin", "Currency", 120),
		_col("Job Profit", "job_profit", "Currency", 130),
	]
	return cols, rows


def _report_parts_consumption(filters):
	from_date, to_date = _date_range(filters)
	rows = frappe.db.sql(
		"""
		SELECT se.project, p.garage_vehicle, sed.item_code, sed.item_name,
		       SUM(CASE WHEN se.purpose = 'Material Issue' THEN sed.qty ELSE 0 END) AS issued,
		       SUM(CASE WHEN se.purpose = 'Material Receipt' THEN sed.qty ELSE 0 END) AS returned,
		       SUM(CASE WHEN se.purpose = 'Material Issue' THEN sed.qty ELSE -sed.qty END) AS net_qty,
		       SUM(CASE WHEN se.purpose = 'Material Issue' THEN sed.amount ELSE -sed.amount END) AS net_cost
		FROM `tabStock Entry` se
		JOIN `tabStock Entry Detail` sed ON sed.parent = se.name
		LEFT JOIN `tabProject` p ON p.name = se.project
		WHERE se.docstatus = 1 AND se.company = %(company)s
		  AND se.project IS NOT NULL AND se.project <> ''
		  AND se.purpose IN ('Material Issue', 'Material Receipt')
		  AND se.posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY se.project, p.garage_vehicle, sed.item_code, sed.item_name
		ORDER BY se.project, sed.item_code
		""",
		{"company": filters.get("company"), "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	cols = [
		_col("Job", "project", "Link", 150, "Project"),
		_col("Vehicle", "garage_vehicle", "Link", 130, "Garage Vehicle"),
		_col("Item", "item_code", "Link", 140, "Item"),
		_col("Item Name", "item_name", "Data", 180),
		_col("Issued", "issued", "Float", 90),
		_col("Returned", "returned", "Float", 90),
		_col("Net Qty", "net_qty", "Float", 90),
		_col("Net Cost", "net_cost", "Currency", 120),
	]
	return cols, rows


def _report_technician_utilization(filters):
	from_date, to_date = _date_range(filters, 30)
	rows = frappe.db.sql(
		"""
		SELECT ts.employee, e.employee_name, td.activity_type,
		       SUM(td.hours) AS actual_hours,
		       SUM(td.billing_hours) AS sold_hours,
		       SUM(td.base_costing_amount) AS labour_cost
		FROM `tabTimesheet Detail` td
		JOIN `tabTimesheet` ts ON ts.name = td.parent
		LEFT JOIN `tabEmployee` e ON e.name = ts.employee
		WHERE ts.docstatus = 1 AND ts.company = %(company)s
		  AND td.project IS NOT NULL AND td.project <> ''
		  AND td.from_time BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY ts.employee, e.employee_name, td.activity_type
		ORDER BY actual_hours DESC
		""",
		{"company": filters.get("company"), "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	cols = [
		_col("Employee", "employee", "Link", 130, "Employee"),
		_col("Employee Name", "employee_name", "Data", 160),
		_col("Activity", "activity_type", "Link", 130, "Activity Type"),
		_col("Actual Hours", "actual_hours", "Float", 110),
		_col("Sold Hours", "sold_hours", "Float", 110),
		_col("Labour Cost", "labour_cost", "Currency", 120),
	]
	return cols, rows


def _report_repeat_repairs(filters):
	from_date, to_date = _date_range(filters)
	rows = frappe.db.sql(
		"""
		SELECT p.name, p.garage_vehicle, p.visit_type, p.rework_of,
		       p.received_on, p.job_outcome, p.warranty_until,
		       orig.received_on AS original_date,
		       DATEDIFF(DATE(p.received_on), DATE(orig.received_on)) AS days_to_comeback,
		       p.total_consumed_material_cost + p.total_costing_amount AS warranty_cost
		FROM `tabProject` p
		LEFT JOIN `tabProject` orig ON orig.name = p.rework_of
		WHERE p.garage_vehicle IS NOT NULL AND p.garage_vehicle <> ''
		  AND p.company = %(company)s
		  AND p.visit_type IN ('Rework', 'Warranty')
		  AND DATE(COALESCE(p.received_on, p.creation)) BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY p.received_on DESC
		""",
		{"company": filters.get("company"), "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	cols = [
		_col("Job", "name", "Link", 150, "Project"),
		_col("Vehicle", "garage_vehicle", "Link", 130, "Garage Vehicle"),
		_col("Visit Type", "visit_type", "Data", 110),
		_col("Original Job", "rework_of", "Link", 150, "Project"),
		_col("Original Date", "original_date", "Date", 120),
		_col("Comeback In (days)", "days_to_comeback", "Int", 130),
		_col("Outcome", "job_outcome", "Data", 110),
		_col("Warranty Until", "warranty_until", "Date", 120),
		_col("Warranty Cost", "warranty_cost", "Currency", 130),
	]
	return cols, rows


# Registered garage reports (garage-specific only; duplicates delegate to native).

_register("Garage WIP Aging", "Project", _report_wip_aging, None)
_register("Job Profitability", "Project", _report_job_profitability, None)
_register("Parts Consumption", "Stock Entry", _report_parts_consumption, None)
_register("Technician Utilization & Efficiency", "Timesheet", _report_technician_utilization, None)
_register("Repeat Repairs & Warranty", "Project", _report_repeat_repairs, None)


@frappe.whitelist(methods=["GET"])
def run_report(report_name: str, filters: dict | str | None = None):
	"""Run a garage registry report or delegate to a permitted native Report."""
	_require_reporting_role()
	if report_name in DEPRECATED_REPORTS:
		frappe.throw(
			_("Report {0} is disabled until a physical count source exists.").format(
				frappe.bold(report_name)
			)
		)
	filters = _parse_filters(filters)

	if report_name in REPORT_REGISTRY:
		_require_company(filters)
		_validate_filters(filters)
		_require_report_permission(report_name)
		cols, data = REPORT_REGISTRY[report_name]["handler"](filters)
		data, pagination = _paginate(data, filters)
		return {
			"report_name": report_name,
			"columns": cols,
			"result": data,
			"rows": data,
			"pagination": pagination,
		}

	if not frappe.db.exists("Report", report_name):
		frappe.throw(_("Report {0} not found").format(report_name))
	_require_report_permission(report_name)

	try:
		from frappe.desk.query_report import run as qr_run

		result = qr_run(report_name, filters=filters)
		if isinstance(result, dict):
			return {
				"report_name": report_name,
				"columns": result.get("columns"),
				"result": result.get("result"),
				"rows": result.get("result"),
			}
		return {"report_name": report_name, "result": result}
	except frappe.PermissionError:
		raise
	except Exception:
		frappe.throw(_("Failed to run report {0}").format(report_name))


def report_result(report_name, filters=None):
	"""Execute a registry report for a native Desk Report, with guards."""
	_require_reporting_role()
	filters = _parse_filters(filters)
	_require_company(filters)
	_validate_filters(filters)
	_require_report_permission(report_name)
	cols, data = REPORT_REGISTRY[report_name]["handler"](filters)
	data, _pagination = _paginate(data, filters)
	return cols, data


def _require_reporting_role():
	if set(REPORT_ROLES) & set(frappe.get_roles()):
		return
	frappe.throw(
		_("You need one of these roles: {0}.").format(", ".join(REPORT_ROLES)),
		frappe.PermissionError,
	)


def _require_report_permission(report_name):
	if not frappe.has_permission("Report", "read", doc=report_name):
		frappe.throw(
			_("You cannot run report {0}.").format(frappe.bold(report_name)),
			frappe.PermissionError,
		)


def _require_company(filters):
	company = filters.get("company")
	if not company:
		frappe.throw(_("Select a Company to run this report."))
	if not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} not found.").format(frappe.bold(company)))


def _validate_filters(filters):
	unknown = set(filters) - ALLOWED_FILTERS
	if unknown:
		frappe.throw(
			_("Unknown report filters: {0}.").format(
				", ".join(sorted(unknown))
			)
		)
	from_date = filters.get("from_date")
	to_date = filters.get("to_date")
	if from_date and to_date:
		span = getdate(to_date) - getdate(from_date)
		if span.days > MAX_RANGE_DAYS:
			frappe.throw(
				_("Date range cannot exceed {0} days.").format(MAX_RANGE_DAYS)
			)


def _paginate(data, filters):
	page_length = min(int(filters.get("limit_page_length") or DEFAULT_PAGE_LENGTH), MAX_PAGE_LENGTH)
	start = max(int(filters.get("start") or 0), 0)
	window = data[start : start + page_length]
	pagination = {
		"start": start,
		"page_length": page_length,
		"total": len(data),
		"has_more": start + page_length < len(data),
	}
	return window, pagination


def _parse_filters(filters):
	if isinstance(filters, str):
		filters = frappe.parse_json(filters) or {}
	return filters or {}
