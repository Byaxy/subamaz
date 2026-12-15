import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate, nowtime

from subamaz.garage import permissions
from subamaz.garage.summary import refresh_project

TOLERANCE = 0.005
STOCK_ROLES = ("Stock User", "Stock Manager", "System Manager")


def part_rows(project, mode="issue"):
	"""Stock work-item rows with pending request/issue quantities."""
	if mode not in ("issue", "request"):
		frappe.throw(_("Mode must be issue or request."))
	settings = frappe.get_single("Garage Settings")
	warehouse = settings.parts_warehouse
	rows = frappe.db.sql(
		"""
		SELECT gwi.name AS work_item, gwi.item AS item_code, gwi.description,
		       gwi.qty AS required_qty, gwi.issued_qty, gwi.returned_qty,
		       gwi.sales_order_item, i.item_name,
		       COALESCE(bin.actual_qty, 0) AS available_qty
		FROM `tabGarage Work Item` gwi
		JOIN `tabItem` i ON i.name = gwi.item
		LEFT JOIN `tabBin` bin ON bin.item_code = i.name AND bin.warehouse = %(warehouse)s
		WHERE gwi.parent = %(project)s
		  AND IFNULL(gwi.item, '') <> ''
		  AND i.is_stock_item = 1
		ORDER BY gwi.idx
		""",
		{"project": project, "warehouse": warehouse},
		as_dict=True,
	)
	if not rows:
		return []
	work_items = [row.work_item for row in rows]
	requested = _requested_quantities(work_items)
	drafted = _draft_issue_quantities(project)
	result = []
	for row in rows:
		net_issued = flt(row.issued_qty) - flt(row.returned_qty)
		if mode == "issue":
			pending = flt(row.required_qty) - net_issued - flt(drafted.get(row.work_item))
		else:
			pending = (
				flt(row.required_qty)
				- net_issued
				- flt(requested.get(row.work_item))
			)
		if pending <= TOLERANCE:
			continue
		row["requested_qty"] = flt(requested.get(row.work_item))
		row["draft_qty"] = flt(drafted.get(row.work_item))
		row["pending_qty"] = pending
		row["warehouse"] = warehouse
		result.append(row)
	return result


def request_parts(project, rows, request_type="Material Issue"):
	"""Optional stock reservation/procurement request for stock work items."""
	doc = frappe.get_doc("Project", project)
	raw = _rows_list(rows)
	mr_type = _request_type(request_type)
	settings = frappe.get_single("Garage Settings")
	existing = _open_request(doc.name, mr_type)
	pending = _pending_map(project, "request")
	if existing and _existing_covers(existing, raw, "Material Request") and _all_pending_empty(raw, pending):
		return existing
	validated = _normalise_part_rows(doc, raw, pending, mode="request")
	if existing:
		request = frappe.get_doc("Material Request", existing)
		if request.docstatus != 0:
			frappe.throw(
				_("Material Request {0} is submitted. Issue the parts or wait for it to close.").format(
					frappe.bold(existing)
				)
			)
		_merge_request(request, validated, settings)
		request.save()
		return existing
	request = frappe.new_doc("Material Request")
	request.material_request_type = mr_type
	request.company = doc.company
	request.transaction_date = nowdate()
	request.schedule_date = nowdate()
	request.project = doc.name
	for row in validated:
		request.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"schedule_date": nowdate(),
				"warehouse": row["warehouse"] or _warehouse(settings),
				"project": doc.name,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": row["work_item"],
			},
		)
	request.insert()
	return request.name


def issue_parts(project, rows, posting_datetime=None):
	"""Create/extend the draft Material Issue — the primary stock consumption flow."""
	doc = frappe.get_doc("Project", project)
	raw = _rows_list(rows)
	settings = frappe.get_single("Garage Settings")
	warehouse = _warehouse(settings)
	existing = _draft_entry(doc.name, "Material Issue")
	pending = _pending_map(project, "issue")
	if existing and _existing_covers(existing, raw, "Stock Entry") and _all_pending_empty(raw, pending):
		return existing
	validated = _normalise_part_rows(doc, raw, pending, mode="issue")
	if existing:
		entry = frappe.get_doc("Stock Entry", existing)
		_merge_entry(entry, validated, settings)
		entry.save()
		return existing
	entry = frappe.new_doc("Stock Entry")
	entry.purpose = "Material Issue"
	entry.stock_entry_type = "Material Issue"
	entry.company = doc.company
	entry.project = doc.name
	entry.posting_date = nowdate()
	entry.posting_time = nowtime()
	for row in validated:
		entry.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"s_warehouse": row["warehouse"] or warehouse,
				"project": doc.name,
				"cost_center": settings.cost_center,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": row["work_item"],
			},
		)
	entry.insert()
	return entry.name


def return_parts(source_stock_entry, rows, posting_datetime=None):
	"""Create a linked Material Receipt returning unused fitted parts to the store."""
	source = frappe.get_doc("Stock Entry", source_stock_entry)
	if source.docstatus != 1 or source.purpose != "Material Issue":
		frappe.throw(_("Only a submitted Material Issue can be returned."))
	raw = _rows_list(rows)
	existing = _draft_return(source.name)
	if existing and _existing_covers(existing, raw, "Stock Entry"):
		return existing
	returnable = {
		(row["item_code"], row.get("work_item") or ""): row["returnable_qty"]
		for row in return_rows(source.name)
	}
	if existing:
		entry = frappe.get_doc("Stock Entry", existing)
	else:
		entry = frappe.new_doc("Stock Entry")
		entry.purpose = "Material Receipt"
		entry.stock_entry_type = "Material Receipt"
		entry.company = source.company
		entry.project = source.project
		entry.garage_return_against = source.name
		entry.posting_date = nowdate()
		entry.posting_time = nowtime()
	existing_rows = {
		(row.item_code, row.get("garage_work_item") or ""): row for row in entry.items
	}
	for row in raw:
		work_item = row.get("work_item") or ""
		item_code = row.get("item_code")
		qty = flt(row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Quantity must be greater than zero."))
		available = flt(returnable.get((item_code, work_item)))
		if qty > available + TOLERANCE:
			frappe.throw(
				_("Cannot return more than the quantity remaining on the Material Issue.")
			)
		original = _source_row(source, row)
		key = (item_code, work_item)
		if key in existing_rows:
			existing_rows[key].qty = flt(existing_rows[key].qty) + qty
			continue
		entry.append(
			"items",
			{
				"item_code": original.item_code,
				"qty": qty,
				"t_warehouse": original.s_warehouse,
				"project": source.project,
				"cost_center": original.cost_center,
				"valuation_rate": original.valuation_rate or original.basic_rate,
				"garage_sales_order_item": original.get("garage_sales_order_item"),
				"garage_work_item": original.get("garage_work_item"),
			},
		)
	if existing:
		entry.save()
	else:
		entry.insert()
	return entry.name


def return_rows(source_stock_entry):
	source = frappe.get_doc("Stock Entry", source_stock_entry)
	if source.docstatus != 1 or source.purpose != "Material Issue":
		frappe.throw(_("Only a submitted Material Issue can be returned."))
	returned = _returned_quantities(source.name)
	rows = []
	for detail in source.items:
		key = (detail.item_code, detail.get("garage_work_item") or "")
		issued = flt(detail.qty)
		already = flt(returned.get(key))
		returnable = issued - already
		if returnable <= TOLERANCE:
			continue
		rows.append(
			{
				"item_code": detail.item_code,
				"item_name": detail.get("item_name"),
				"description": detail.get("description"),
				"issued_qty": issued,
				"returned_qty": already,
				"returnable_qty": returnable,
				"work_item": detail.get("garage_work_item"),
				"warehouse": detail.get("s_warehouse"),
			}
		)
	return rows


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


def _pending_map(project, mode):
	return {row["work_item"]: row["pending_qty"] for row in part_rows(project, mode)}


def _normalise_part_rows(doc, rows, pending, mode):
	if not rows:
		frappe.throw(_("Add at least one part row."))
	normalised = []
	for row in rows:
		work_item = row.get("work_item")
		if not work_item:
			frappe.throw(_("Select a stock work item."))
		gwi = frappe.db.get_value(
			"Garage Work Item",
			work_item,
			["parent", "item", "sales_order_item", "description"],
			as_dict=True,
		)
		if not gwi or gwi.parent != doc.name:
			frappe.throw(_("Work item {0} does not belong to this job.").format(work_item))
		if not gwi.item or not cint(frappe.db.get_value("Item", gwi.item, "is_stock_item")):
			frappe.throw(_("Only stock work items can be requested or issued."))
		qty = flt(row.get("qty"))
		if qty <= 0:
			frappe.throw(_("Quantity must be greater than zero."))
		allowed = flt(pending.get(work_item))
		if qty > allowed + TOLERANCE:
			frappe.throw(
				_("Requested quantity for {0} exceeds the pending quantity ({1}).").format(
					frappe.bold(gwi.description or gwi.item), allowed
				)
			)
		normalised.append(
			{
				"work_item": work_item,
				"item_code": gwi.item,
				"qty": qty,
				"sales_order_item": gwi.sales_order_item,
				"warehouse": row.get("warehouse"),
				"description": gwi.description,
			}
		)
	return normalised


def _existing_covers(existing, rows, doctype):
	doc = frappe.get_doc(doctype, existing)
	by_work_item = {
		row.get("garage_work_item"): row
		for row in doc.get("items") or []
		if row.get("garage_work_item")
	}
	for row in rows:
		work_item = row.get("work_item")
		if not work_item or work_item not in by_work_item:
			return False
		if flt(by_work_item[work_item].qty) + TOLERANCE < flt(row.get("qty")):
			return False
	return True


def _all_pending_empty(rows, pending):
	return all(flt(pending.get(row.get("work_item"))) <= TOLERANCE for row in rows)


def _merge_request(request, rows, settings):
	existing = {
		row.get("garage_work_item"): row
		for row in request.items
		if row.get("garage_work_item")
	}
	for row in rows:
		key = row["work_item"]
		if key in existing:
			existing[key].qty = flt(existing[key].qty) + flt(row["qty"])
			continue
		request.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"schedule_date": nowdate(),
				"warehouse": row["warehouse"] or _warehouse(settings),
				"project": request.project,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": key,
			},
		)


def _merge_entry(entry, rows, settings):
	existing = {
		row.get("garage_work_item"): row
		for row in entry.items
		if row.get("garage_work_item")
	}
	for row in rows:
		key = row["work_item"]
		if key in existing:
			existing[key].qty = flt(existing[key].qty) + flt(row["qty"])
			continue
		entry.append(
			"items",
			{
				"item_code": row["item_code"],
				"qty": row["qty"],
				"s_warehouse": row["warehouse"] or _warehouse(settings),
				"project": entry.project,
				"cost_center": settings.cost_center,
				"garage_sales_order_item": row.get("sales_order_item"),
				"garage_work_item": key,
			},
		)


def _requested_quantities(work_items):
	if not work_items:
		return {}
	rows = frappe.db.sql(
		"""
		SELECT mri.garage_work_item, COALESCE(SUM(mri.qty), 0) AS qty
		FROM `tabMaterial Request Item` mri
		JOIN `tabMaterial Request` mr ON mr.name = mri.parent
		WHERE mri.garage_work_item IN %(items)s AND mr.docstatus < 2
		GROUP BY mri.garage_work_item
		""",
		{"items": tuple(work_items)},
		as_dict=True,
	)
	return {row.garage_work_item: flt(row.qty) for row in rows}


def _draft_issue_quantities(project):
	rows = frappe.db.sql(
		"""
		SELECT sed.garage_work_item, COALESCE(SUM(sed.qty), 0) AS qty
		FROM `tabStock Entry Detail` sed
		JOIN `tabStock Entry` se ON se.name = sed.parent
		WHERE se.project = %(project)s AND se.docstatus = 0
		  AND se.purpose = 'Material Issue'
		  AND IFNULL(sed.garage_work_item, '') <> ''
		GROUP BY sed.garage_work_item
		""",
		{"project": project},
		as_dict=True,
	)
	return {row.garage_work_item: flt(row.qty) for row in rows}


def _returned_quantities(source):
	rows = frappe.db.sql(
		"""
		SELECT sed.item_code, IFNULL(sed.garage_work_item, '') AS garage_work_item,
		       COALESCE(SUM(sed.qty), 0) AS qty
		FROM `tabStock Entry Detail` sed
		JOIN `tabStock Entry` se ON se.name = sed.parent
		WHERE se.garage_return_against = %(source)s AND se.docstatus < 2
		GROUP BY sed.item_code, IFNULL(sed.garage_work_item, '')
		""",
		{"source": source},
		as_dict=True,
	)
	return {(row.item_code, row.garage_work_item): flt(row.qty) for row in rows}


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
			"Garage Work Item",
			work_item,
			"stock_entry",
			name if sign > 0 else None,
			update_modified=False,
		)


def _rows_list(rows):
	if isinstance(rows, str):
		rows = frappe.parse_json(rows)
	return list(rows or [])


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
	frappe.throw(_("Item {0} is not on the source Material Issue.").format(row.get("item_code")))
