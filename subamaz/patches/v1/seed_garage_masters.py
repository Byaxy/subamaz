import frappe
from frappe import _

MODULE = "Subamaz"
ITEMS = [
	{"item_code": "Check-up Fee", "item_name": "Check-up Fee", "is_stock_item": 0, "is_sales_item": 1, "is_purchase_item": 0},
	{"item_code": "Job Part", "item_name": "Job Part", "is_stock_item": 0, "is_sales_item": 1, "is_purchase_item": 1},
	{"item_code": "Labour", "item_name": "Labour", "is_stock_item": 0, "is_sales_item": 1, "is_purchase_item": 0},
	{"item_code": "Outsourced Work", "item_name": "Outsourced Work", "is_stock_item": 0, "is_sales_item": 1, "is_purchase_item": 1},
]
LOST_REASONS = ["Price", "Delay", "Went Elsewhere", "Not Needed", "Other"]


def execute():
	_ensure_item_group()
	for item in ITEMS:
		_ensure_item(item)
	_ensure_project_type()
	_ensure_lost_reasons()
	_enable_expired_quotation_orders()
	_append_job_naming_series()
	_show_skip_delivery_note()
	_seed_garage_settings()


def _ensure_item_group():
	if frappe.db.exists("Item Group", {"item_group_name": "Garage Services"}):
		return
	frappe.get_doc(
		{
			"doctype": "Item Group",
			"item_group_name": "Garage Services",
			"parent_item_group": "All Item Groups",
			"is_group": 0,
		}
	).insert(ignore_permissions=True)


def _ensure_item(spec):
	if frappe.db.exists("Item", spec["item_code"]):
		return
	uom = frappe.db.get_value("UOM", "Nos") or frappe.get_all("UOM", pluck="name", limit=1)[0]
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": spec["item_code"],
			"item_name": spec["item_name"],
			"item_group": "Garage Services",
			"stock_uom": uom,
			"is_stock_item": spec["is_stock_item"],
			"is_sales_item": spec["is_sales_item"],
			"is_purchase_item": spec["is_purchase_item"],
		}
	).insert(ignore_permissions=True)


def _ensure_project_type():
	if frappe.db.exists("Project Type", "Vehicle Repair"):
		return
	frappe.get_doc(
		{"doctype": "Project Type", "project_type": "Vehicle Repair"}
	).insert(ignore_permissions=True)


def _ensure_lost_reasons():
	for reason in LOST_REASONS:
		if frappe.db.exists("Quotation Lost Reason", {"order_lost_reason": reason}):
			continue
		frappe.get_doc(
			{"doctype": "Quotation Lost Reason", "order_lost_reason": reason}
		).insert(ignore_permissions=True)


def _enable_expired_quotation_orders():
	frappe.db.set_single_value(
		"Selling Settings", "allow_sales_order_creation_for_expired_quotation", 1
	)


def _append_job_naming_series():
	_set_property(
		"Project",
		"naming_series",
		"options",
		"PROJ-.####\nJOB-.YYYY.-.####",
	)
	_set_property("Project", "naming_series", "default", "JOB-.YYYY.-.####")


def _show_skip_delivery_note():
	# The field is hidden for Sales orders; the garage flow needs it visible.
	_set_property("Sales Order", "skip_delivery_note", "depends_on", "")


def _seed_garage_settings():
	company = _resolve_company()
	warehouse = _parts_warehouse(company)
	cost_center = frappe.db.get_value("Company", company, "cost_center")
	values = {
		"company": company,
		"cost_center": cost_center,
		"project_type": "Vehicle Repair",
		"job_naming_series": "JOB-.YYYY.-.####",
		"parts_warehouse": warehouse,
		"enable_checkup_fee": 1,
		"checkup_fee_item": "Check-up Fee",
		"job_part_item": "Job Part",
		"default_warranty_days": 30,
	}
	for field, value in values.items():
		if value is not None:
			frappe.db.set_single_value("Garage Settings", field, value)


def _resolve_company():
	company = frappe.defaults.get_global_default("company")
	if company and frappe.db.exists("Company", company):
		return company
	candidates = frappe.get_all("Company", filters={"company_name": "SubaMaz"}, pluck="name")
	if len(candidates) != 1:
		frappe.throw(
			_("Cannot resolve the SubaMaz company: expected exactly one match, found {0}.").format(
				len(candidates)
			)
		)
	return candidates[0]


def _parts_warehouse(company):
	warehouses = frappe.get_all(
		"Warehouse", filters={"company": company, "is_group": 0}, pluck="name"
	)
	if "Stores - SM" in warehouses:
		return "Stores - SM"
	return warehouses[0] if warehouses else None


def _set_property(dt, fieldname, prop, value):
	name = frappe.db.get_value(
		"Property Setter",
		{"doc_type": dt, "field_name": fieldname, "property": prop},
	)
	if name:
		frappe.db.set_value("Property Setter", name, "value", value)
		return
	frappe.get_doc(
		{
			"doctype": "Property Setter",
			"doctype_or_field": "DocField",
			"doc_type": dt,
			"field_name": fieldname,
			"property": prop,
			"value": value,
			"module": MODULE,
		}
	).insert(ignore_permissions=True)
