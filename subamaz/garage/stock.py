import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate, nowtime

from subamaz.garage import permissions
from subamaz.garage.summary import refresh_project

TOLERANCE = 0.005
STOCK_ROLES = ("Stock User", "Stock Manager", "System Manager")


def request_parts(project, rows, request_type="Material Issue"):
	"""Create (or reuse) a native Material Request for the approved requirement."""
	doc = frappe.get_doc("Project", project)
	rows = _normalise(rows)
	mr_type = _request_type(request_type)
	existing = _open_request(doc.name, mr_type)
	if existing:
		return existing
	settings = frappe.get_single("Garage Settings")
	request = frappe.new_doc("Material Request")
	request.material_request_type = mr_type
	request.company = doc.company
	request.transaction_date = nowdate()
	request.schedule_date = nowdate()
	request.project = doc.name
	for row in rows:
		request.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"schedule_date": row.get("schedule_date") or nowdate(),
				"warehouse": row.get("warehouse") or _warehouse(settings),
				"project": doc.name,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": row.get("work_item"),
			},
		)
	request.insert()
	return request.name


def issue_parts(project, rows, posting_datetime=None):
	"""Create a draft Material Issue; a stock role submits it after review."""
	doc = frappe.get_doc("Project", project)
	rows = _normalise(rows)
	existing = _draft_entry(doc.name, "Material Issue")
	if existing:
		return existing
	settings = frappe.get_single("Garage Settings")
	warehouse = _warehouse(settings)
	entry = frappe.new_doc("Stock Entry")
	entry.purpose = "Material Issue"
	entry.stock_entry_type = "Material Issue"
	entry.company = doc.company
	entry.project = doc.name
	entry.posting_date = nowdate()
	entry.posting_time = nowtime()
	for row in rows:
		source = row.get("warehouse") or warehouse
		entry.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"s_warehouse": source,
				"project": doc.name,
				"cost_center": settings.cost_center,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": row.get("work_item"),
			},
		)
	entry.insert()
	return entry.name


def return_parts(source_stock_entry, rows, posting_datetime=None):
	"""Create a linked Material Receipt returning unused fitted parts to the store."""
	source = frappe.get_doc("Stock Entry", source_stock_entry)
	if source.docstatus != 1 or source.purpose != "Material Issue":
		frappe.throw(_("Only a submitted Material Issue can be returned."))
	rows = _normalise(rows)
	existing = _draft_return(source.name)
	if existing:
		return existing
	entry = frappe.new_doc("Stock Entry")
	entry.purpose = "Material Receipt"
	entry.stock_entry_type = "Material Receipt"
	entry.company = source.company
	entry.project = source.project
	entry.garage_return_against = source.name
	entry.posting_date = nowdate()
	entry.posting_time = nowtime()
	for row in rows:
		original = _source_row(source, row)
		_validate_return_qty(source, original, row["qty"])
		entry.append(
			"items",
			{
				"item_code": original.item_code,
				"qty": row["qty"],
				"t_warehouse": original.s_warehouse,
				"project": source.project,
				"cost_center": original.cost_center,
				"valuation_rate": original.valuation_rate or original.basic_rate,
				"garage_sales_order_item": original.get("garage_sales_order_item"),
				"garage_work_item": original.get("garage_work_item"),
			},
		)
	entry.insert()
	return entry.name


def submit_stock_entry(name):
	permissions.require(*STOCK_ROLES)
	entry = frappe.get_doc("Stock Entry", name, for_update=True)
	if entry.docstatus != 0:
		frappe.throw(_("Only a draft Stock Entry can be submitted."))
	entry.submit()
	return {"stock_entry": entry.name}


def validate_sales_invoice_route(doc, method=None):
	"""A garage stock line may consume inventory through exactly one route."""
	if not doc.get("project"):
		return
	stock_rows = [
		row
		for row in doc.get("items") or []
		if cint(frappe.db.get_value("Item", row.item_code, "is_stock_item"))
	]
	if not stock_rows:
		return
	if cint(doc.get("update_stock")):
		frappe.throw(
			_("Garage parts are issued through a Stock Entry; do not update stock on the invoice.")
		)
	for row in stock_rows:
		if row.get("delivery_note"):
			frappe.throw(
				_("Garage parts are issued through a Stock Entry, not a Delivery Note.")
			)


def on_stock_entry_change(doc, method=None):
	if not doc.get("project"):
		return
	if doc.purpose == "Material Issue":
		_apply_issue(doc, sign=1 if method == "on_submit" else -1)
	elif doc.purpose == "Material Receipt" and doc.get("garage_return_against"):
		_apply_return(doc, sign=1 if method == "on_submit" else -1)
	refresh_project(doc.project)


def open_stock_documents(project):
	return frappe.get_all(
		"Stock Entry",
		filters={
			"project": project,
			"docstatus": 0,
			"purpose": ["in", ["Material Issue", "Material Receipt"]],
		},
		pluck="name",
	)


def issued_quantities(project):
	rows = frappe.db.sql(
		"""
		SELECT garage_work_item, COALESCE(SUM(qty), 0) AS qty
		FROM `tabStock Entry Detail`
		WHERE parenttype = 'Stock Entry' AND parent IN (
			SELECT name FROM `tabStock Entry`
			WHERE project = %s AND docstatus = 1 AND purpose = 'Material Issue'
		)
		  AND IFNULL(garage_work_item, '') <> ''
		GROUP BY garage_work_item
		""",
		project,
		as_dict=True,
	)
	return {row.garage_work_item: flt(row.qty) for row in rows}


def _apply_issue(entry, sign):
	for row in entry.items:
		_work_item_delta(row, "issued_qty", row.qty * sign)
		_mark_entry(row, entry.name, sign)


def _apply_return(entry, sign):
	for row in entry.items:
		_work_item_delta(row, "returned_qty", row.qty * sign)


def _work_item_delta(row, field, delta):
	name = row.get("garage_work_item")
	if not name or not frappe.db.exists("Garage Work Item", name):
		return
	current = flt(frappe.db.get_value("Garage Work Item", name, field))
	frappe.db.set_value(
		"Garage Work Item",
		name,
		{field: max(current + flt(delta), 0)},
		update_modified=False,
	)


def _mark_entry(row, name, sign):
	work_item = row.get("garage_work_item")
	if work_item and frappe.db.exists("Garage Work Item", work_item):
		frappe.db.set_value(
			"Garage Work Item", work_item, "stock_entry", name if sign > 0 else None,
			update_modified=False,
		)


def _normalise(rows):
	if isinstance(rows, str):
		rows = frappe.parse_json(rows)
	rows = list(rows or [])
	if not rows:
		frappe.throw(_("Add at least one part row."))
	normalised = []
	for row in rows:
		item_code = row.get("item_code")
		if not item_code or not frappe.db.exists("Item", item_code):
			frappe.throw(_("Item {0} not found.").format(item_code))
		qty = flt(row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Quantity must be greater than zero."))
		normalised.append(
			{
				"item_code": item_code,
				"qty": qty,
				"warehouse": row.get("warehouse"),
				"sales_order_item": row.get("sales_order_item"),
				"work_item": row.get("work_item"),
			}
		)
	return normalised


def _request_type(value):
	if value not in ("Material Issue", "Purchase"):
		frappe.throw(_("Request type must be Material Issue or Purchase."))
	return value


def _warehouse(settings):
	warehouse = settings.parts_warehouse
	if not warehouse:
		frappe.throw(_("Set the Parts Warehouse in Garage Settings."))
	return warehouse


def _open_request(project, request_type):
	return frappe.db.get_value(
		"Material Request",
		{
			"project": project,
			"material_request_type": request_type,
			"docstatus": ["<", 2],
		},
		"name",
	)


def _draft_entry(project, purpose):
	return frappe.db.get_value(
		"Stock Entry",
		{"project": project, "purpose": purpose, "docstatus": 0},
		"name",
	)


def _draft_return(source):
	return frappe.db.get_value(
		"Stock Entry",
		{"garage_return_against": source, "docstatus": 0},
		"name",
	)


def _source_row(source, row):
	work_item = row.get("work_item")
	for detail in source.items:
		if detail.item_code != row["item_code"]:
			continue
		if work_item and detail.get("garage_work_item") != work_item:
			continue
		return detail
	frappe.throw(_("Item {0} is not on the source Material Issue.").format(row["item_code"]))


def _validate_return_qty(source, original, qty):
	already = 0.0
	returns = frappe.get_all(
		"Stock Entry",
		filters={"garage_return_against": source.name, "docstatus": ["<", 2]},
		pluck="name",
	)
	for name in returns:
		doc = frappe.get_doc("Stock Entry", name)
		for detail in doc.items:
			if detail.item_code == original.item_code and detail.get("garage_work_item") == original.get("garage_work_item"):
				already += flt(detail.qty)
	if flt(qty) + already > flt(original.qty) + TOLERANCE:
		frappe.throw(
			_("Cannot return more than the quantity issued on this Material Issue.")
		)
