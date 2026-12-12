import frappe
from frappe.utils import now_datetime

from subamaz.garage.credits import CREDIT_FIELD, outstanding_invoices
from subamaz.garage.transitions import action


def execute():
	"""Convert the legacy release_on_credit boolean into scoped child rows."""
	if not frappe.get_meta("Project").has_field(CREDIT_FIELD):
		return
	for row in frappe.get_all("Project", filters={"release_on_credit": 1}, pluck="name"):
		doc = frappe.get_doc("Project", row)
		if doc.get(CREDIT_FIELD):
			continue
		reason = doc.release_reason or "Legacy credit release"
		released_by = doc.released_by or "Administrator"
		released_on = now_datetime()
		created = 0
		for invoice in outstanding_invoices(doc):
			doc.append(
				CREDIT_FIELD,
				{
					"sales_invoice": invoice.name,
					"approved_outstanding_amount": invoice.outstanding,
					"reason": reason,
					"released_by": released_by,
					"released_on": released_on,
				},
			)
			created += 1
		if created:
			with action():
				doc.save(ignore_permissions=True)
