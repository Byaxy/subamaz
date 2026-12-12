import frappe
from frappe import _

GUARD_FIELDS = (
	"company",
	"party_type",
	"party",
	"paid_amount",
	"received_amount",
	"mode_of_payment",
	"reference_no",
	"reference_date",
	"paid_from_account_currency",
	"paid_to_account_currency",
)


def validate_payment_entry(doc, method=None):
	"""Block edits to a Payment Entry once a live Receipt covers it."""
	before = doc.get_doc_before_save()
	if not before:
		return
	receipt = before.get("custom_receipt") or doc.get("custom_receipt")
	if not receipt or frappe.db.get_value("Receipt", receipt, "docstatus") != 1:
		return
	if doc.get("_action") == "cancel":
		return
	changed = [field for field in GUARD_FIELDS if before.get(field) != doc.get(field)]
	if _references_changed(doc, before):
		changed.append("references")
	if changed:
		frappe.throw(
			_(
				"Payment Entry is receipted by {0}. Cancel the Receipt before editing it."
			).format(frappe.bold(receipt))
		)


def guard_payment_entry_cancel(doc, method=None):
	receipt = doc.get("custom_receipt")
	if receipt and frappe.db.get_value("Receipt", receipt, "docstatus") == 1:
		frappe.throw(
			_("Cancel Receipt {0} before cancelling this Payment Entry.").format(
				frappe.bold(receipt)
			)
		)


def _references_changed(doc, before):
	return _reference_signature(doc) != _reference_signature(before)


def _reference_signature(doc):
	return sorted(
		(
			row.reference_doctype,
			row.reference_name,
			round(float(row.allocated_amount or 0), 2),
		)
		for row in doc.get("references") or []
	)
