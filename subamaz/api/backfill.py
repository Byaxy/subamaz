import frappe
from frappe import _

from subamaz.garage import backfill as service


@frappe.whitelist(methods=["GET"])
def preview(filters: dict | str | None = None):
	_require_manager()
	return service.inspect(_parse(filters))


@frappe.whitelist(methods=["GET"])
def sync_vehicle_history(garage_vehicle: str):
	_require_manager()
	return service.inspect({"garage_vehicle": garage_vehicle})


@frappe.whitelist(methods=["POST"])
def create_batch(filters: dict | str | None = None):
	_require_manager()
	return {"batch": service.create_batch(_parse(filters))}


@frappe.whitelist(methods=["POST"])
def review_batch(batch: str, backup_reference: str | None = None, dry_run_confirmed: int = 0):
	_require_manager()
	return {"batch": service.review_batch(batch, backup_reference, dry_run_confirmed)}


@frappe.whitelist(methods=["POST"])
def run_batch(batch: str, expected_hash: str | None = None):
	_require_manager()
	return service.run_batch(batch, expected_hash)


@frappe.whitelist(methods=["GET"])
def get_batch(batch: str):
	_require_manager()
	doc = frappe.get_doc("Garage Backfill Batch", batch)
	return {
		"name": doc.name,
		"status": doc.status,
		"proposal_hash": doc.proposal_hash,
		"baseline": frappe.parse_json(doc.baseline_json or "{}"),
		"reconciliation": frappe.parse_json(doc.reconciliation_json or "{}"),
		"items": [
			{
				"source_doctype": item.source_doctype,
				"source_name": item.source_name,
				"action": item.action,
				"status": item.status,
				"proposed_project": item.proposed_project,
				"changed_rows": item.changed_rows,
				"comments": item.comments,
				"gl_result": item.gl_result,
				"sle_result": item.sle_result,
				"error": item.error,
			}
			for item in doc.items
		],
	}


@frappe.whitelist(methods=["POST"])
def commit(proposal: dict | str | None = None, override_reason: str | None = None):
	frappe.throw(
		_("Client-proposed backfill writes are disabled. Use create_batch and run_batch."),
		frappe.PermissionError,
	)


@frappe.whitelist(methods=["POST"])
def assign_documents(doctype: str, name: str, project: str | None = None, **kwargs):
	frappe.throw(
		_("Direct backfill assignment is disabled. Use create_batch and run_batch."),
		frappe.PermissionError,
	)


def _parse(value):
	if not value:
		return {}
	return frappe.parse_json(value) if isinstance(value, str) else value


def _require_manager():
	if not set(("Garage Manager", "System Manager")) & set(frappe.get_roles()):
		frappe.throw(_("Only a Garage Manager can backfill."), frappe.PermissionError)
