import frappe
from frappe import _
from frappe.utils import flt

TAX_KEYS = (
	"charge_type",
	"account_head",
	"description",
	"rate",
	"cost_center",
	"included_in_print_rate",
	"included_in_paid_amount",
	"row_id",
)


def apply_taxes(doc):
	"""Apply the configured garage tax policy without hardcoded deletion."""
	settings = frappe.get_single("Garage Settings")
	doc.set("taxes", [])
	if settings.tax_policy == "Template" and settings.garage_tax_template:
		template = frappe.get_doc(
			"Sales Taxes and Charges Template", settings.garage_tax_template
		)
		doc.taxes_and_charges = template.name
		for tax in template.taxes:
			doc.append("taxes", {key: tax.get(key) for key in TAX_KEYS})
	else:
		doc.taxes_and_charges = None
	return doc


def validate_single_currency(doc, company):
	currency = frappe.db.get_value("Company", company, "default_currency")
	if doc.get("currency") and doc.currency != currency:
		frappe.throw(
			_("Garage documents must use the company currency {0}.").format(
				frappe.bold(currency)
			)
		)


def close_residual_orders(project):
	"""Close Sales Orders whose remaining quantity will not be worked on."""
	closed = []
	orders = frappe.get_all(
		"Sales Order",
		filters={"project": project, "docstatus": 1},
		fields=["name", "per_billed", "status"],
	)
	for order in orders:
		if order.status == "Closed" or flt(order.per_billed) >= 99.99:
			continue
		frappe.db.set_value(
			"Sales Order", order.name, "status", "Closed", update_modified=False
		)
		closed.append(order.name)
	return closed
