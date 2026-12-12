import hashlib
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, nowdate

from subamaz.garage.project import make_project_name
from subamaz.garage.summary import refresh_project

ITEM_TABLE = {
	"Sales Order": "Sales Order Item",
	"Sales Invoice": "Sales Invoice Item",
	"Delivery Note": "Delivery Note Item",
	"Purchase Invoice": "Purchase Invoice Item",
	"Purchase Order": "Purchase Order Item",
	"Stock Entry": "Stock Entry Detail",
}
STAGES = ("Approved", "In Repair", "Quality Check", "Ready")
TOLERANCE = 0.005


def inspect(filters=None):
	items = _build_items(filters or {})
	return {
		"items": [
			{
				"source_doctype": item["source_doctype"],
				"source_name": item["source_name"],
				"action": item["action"],
				"conflict_reason": item.get("conflict_reason"),
				"proposal": frappe.parse_json(item["proposed_json"]),
			}
			for item in items
		],
		"totals": {
			"items": len(items),
			"amount": sum(flt(frappe.parse_json(item["proposed_json"]).get("amount")) for item in items),
		},
	}


def create_batch(filters=None):
	filters = filters or {}
	items = _build_items(filters)
	batch = frappe.new_doc("Garage Backfill Batch")
	batch.filters_json = frappe.as_json(filters)
	batch.requested_by = frappe.session.user
	batch.baseline_json = frappe.as_json(
		{
			"items": len(items),
			"amount": sum(
				flt(frappe.parse_json(item["proposed_json"]).get("amount")) for item in items
			),
		}
	)
	batch.proposal_hash = _proposal_hash(items)
	batch.status = "Draft"
	for item in items:
		batch.append("items", item)
	batch.insert()
	return batch.name


def review_batch(name, backup_reference=None, dry_run_confirmed=0):
	batch = frappe.get_doc("Garage Backfill Batch", name)
	if batch.status != "Draft":
		frappe.throw(_("Only a Draft batch can be reviewed."))
	if not backup_reference or not cint(dry_run_confirmed):
		frappe.throw(_("Record a backup reference and confirm the dry run before review."))
	batch.status = "Reviewed"
	batch.backup_reference = backup_reference
	batch.dry_run_confirmed = 1
	batch.reviewed_by = frappe.session.user
	batch.reviewed_on = now_datetime()
	batch.save()
	return batch.name


def run_batch(name, expected_hash=None):
	batch = frappe.get_doc("Garage Backfill Batch", name)
	if batch.status != "Reviewed":
		frappe.throw(_("Only a Reviewed batch can run."))
	if expected_hash and expected_hash != batch.proposal_hash:
		frappe.throw(_("The proposal hash does not match this batch."))
	batch.status = "Running"
	batch.started_on = now_datetime()
	batch.save()
	frappe.enqueue(
		"subamaz.garage.backfill.process_batch",
		queue="long",
		timeout=3600,
		batch=name,
	)
	return {"batch": name, "queued": True}


def process_batch(batch):
	name = batch if isinstance(batch, str) else batch.name
	batch = frappe.get_doc("Garage Backfill Batch", name)
	if batch.status not in ("Running", "Reviewed"):
		return {"batch": name, "status": batch.status}
	if batch.status == "Reviewed":
		batch.status = "Running"
		batch.started_on = now_datetime()
		batch.save()
	counts = {"processed": 0, "changed": 0, "skipped": 0, "conflict": 0, "failed": 0}
	for index, item in enumerate(batch.items):
		if item.status in ("Done", "Skipped", "Conflict"):
			continue
		batch.current_position = index
		try:
			result = _apply_item(batch, item)
			item.status = result["status"]
			if result["status"] == "Done":
				counts["changed" if result.get("changed") else "processed"] += 1
			elif result["status"] == "Skipped":
				counts["skipped"] += 1
			elif result["status"] == "Conflict":
				counts["conflict"] += 1
		except Exception as exc:
			item.status = "Failed"
			item.error = str(exc)[:500]
			counts["failed"] += 1
			batch.last_error = item.error
		counts["processed"] += 1
		batch.processed_items = counts["processed"]
		batch.changed_items = counts["changed"]
		batch.skipped_items = counts["skipped"]
		batch.conflict_items = counts["conflict"]
		batch.failed_items = counts["failed"]
		batch.save()
	_finalize(batch, counts)
	return {"batch": name, "status": batch.status, **counts}


def _finalize(batch, counts):
	if counts["failed"]:
		batch.status = "Failed"
	elif counts["conflict"] or _has_warnings(batch):
		batch.status = "Completed with Warnings"
	else:
		batch.status = "Completed"
	batch.completed_on = now_datetime()
	batch.reconciliation_json = frappe.as_json(_reconciliation(batch))
	batch.save()


def _has_warnings(batch):
	return any(item.status == "Conflict" for item in batch.items) or any(
		"warning" in (item.gl_result or "").lower()
		or "warning" in (item.sle_result or "").lower()
		for item in batch.items
	)


def _reconciliation(batch):
	return {
		"total": len(batch.items),
		"changed": sum(1 for item in batch.items if item.status == "Done" and cint(item.changed_rows)),
		"unchanged": sum(1 for item in batch.items if item.status == "Done" and not cint(item.changed_rows)),
		"skipped": sum(1 for item in batch.items if item.status == "Skipped"),
		"conflict": sum(1 for item in batch.items if item.status == "Conflict"),
		"failed": sum(1 for item in batch.items if item.status == "Failed"),
		"changed_rows": sum(cint(item.changed_rows) for item in batch.items),
		"comments": sum(cint(item.comments) for item in batch.items),
	}


def _build_items(filters):
	items = []
	seen_invoices = set()
	stage = filters.get("stage") or "Delivered"
	still_in_garage = bool(filters.get("still_in_garage"))
	for order in _orders(filters):
		vehicle = _resolve_vehicle(order.customer, order.garage_vehicle, infer=True)
		if not vehicle:
			items.append(_skip("Sales Order", order.name, "No vehicle"))
			continue
		invoices = _invoices_for_order(order.name, filters)
		payments = _payments_for_invoices(invoices)
		dns = _delivery_notes_for_order(order.name)
		item = _proposal(
			"Sales Order",
			order.name,
			order.customer,
			vehicle,
			order.company,
			order.get("project"),
			invoices,
			payments,
			dns,
			order.transaction_date,
			stage,
			still_in_garage,
			order.get("modified"),
		)
		items.append(item)
		seen_invoices.update(invoices)
	for invoice in _direct_invoices(seen_invoices, filters):
		if not invoice.garage_vehicle:
			items.append(_skip("Sales Invoice", invoice.name, "Counter sale without vehicle"))
			continue
		payments = _payments_for_invoices([invoice.name])
		item = _proposal(
			"Sales Invoice",
			invoice.name,
			invoice.customer,
			invoice.garage_vehicle,
			invoice.company,
			invoice.get("project"),
			[invoice.name],
			payments,
			[],
			invoice.posting_date,
			stage,
			still_in_garage,
			invoice.get("modified"),
		)
		items.append(item)
	for quotation in _orphan_quotations(seen_invoices, filters):
		items.append(_skip("Quotation", quotation.name, "Quotation only; assign manually"))
	return items


def _proposal(
	doctype,
	name,
	customer,
	vehicle,
	company,
	existing_project,
	invoices,
	payments,
	dns,
	date,
	stage,
	still_in_garage,
	modified,
):
	item_projects = _item_projects(doctype, name)
	conflict = _mixed_project(existing_project, item_projects)
	action = "Create"
	if conflict:
		action = "Conflict"
	elif existing_project:
		action = "Link" if any(not p for p in item_projects) else "Skip"
	proposal = {
		"customer": customer,
		"vehicle": vehicle,
		"company": company,
		"existing_project": existing_project,
		"invoices": invoices,
		"payments": payments,
		"delivery_notes": dns,
		"received_on": date,
		"delivered_on": date,
		"still_in_garage": still_in_garage,
		"stage": stage,
		"amount": _invoice_amount(invoices),
		"item_projects": item_projects,
	}
	return {
		"source_doctype": doctype,
		"source_name": name,
		"source_fingerprint": _fingerprint(doctype, name, modified),
		"customer": customer,
		"garage_vehicle": vehicle,
		"company": company,
		"candidate_source": doctype,
		"existing_project": existing_project,
		"action": action,
		"status": "Pending",
		"conflict_reason": "Mixed item-level Project values" if conflict else None,
		"proposed_json": frappe.as_json(proposal),
	}


def _skip(doctype, name, reason):
	return {
		"source_doctype": doctype,
		"source_name": name,
		"action": "Skip",
		"status": "Pending",
		"conflict_reason": reason,
		"proposed_json": frappe.as_json({"reason": reason}),
	}


def _apply_item(batch, item):
	proposal = frappe.parse_json(item.proposed_json or "{}")
	if item.action == "Skip":
		return {"status": "Skipped"}
	if item.action == "Conflict":
		return {"status": "Conflict"}
	current = _fingerprint(item.source_doctype, item.source_name)
	if current != item.source_fingerprint:
		item.conflict_reason = "Source changed after preview"
		return {"status": "Conflict"}
	project = item.existing_project
	created = False
	if not project:
		project = _create_project(item, proposal)
		created = True
	documents = _documents(item, proposal)
	changes = 0
	comments = 0
	gl_results = []
	sle_results = []
	for doctype, name in documents:
		doc = frappe.get_doc(doctype, name, for_update=True)
		doc_changes = _apply_dimensions(doc, project, proposal, batch)
		if doc_changes:
			doc.add_comment(
				"Comment",
				text=_("Backfilled to Garage Job {0} by {1}").format(
					project, frappe.session.user
				),
			)
			comments += 1
		changes += doc_changes
		gl_results.append(_repost_gl(doc, doc_changes))
		sle_results.append(_tag_sle(batch, doc, project))
	old_project = item.existing_project
	if old_project and old_project != project:
		refresh_project(old_project)
	refresh_project(project)
	item.proposed_project = project
	item.changed_rows = changes
	item.comments = comments
	item.gl_result = "; ".join(filter(None, gl_results))[:140]
	item.sle_result = "; ".join(filter(None, sle_results))[:140]
	item.applied_json = frappe.as_json(
		{"project": project, "created": created, "changed_rows": changes}
	)
	return {"status": "Done", "changed": bool(changes)}


def _documents(item, proposal):
	rows = [(item.source_doctype, item.source_name)]
	for doctype, key in (
		("Sales Invoice", "invoices"),
		("Payment Entry", "payments"),
		("Delivery Note", "delivery_notes"),
	):
		for name in proposal.get(key) or []:
			rows.append((doctype, name))
	seen = set()
	unique = []
	for doctype, name in rows:
		if (doctype, name) in seen:
			continue
		seen.add((doctype, name))
		if frappe.db.exists(doctype, name):
			unique.append((doctype, name))
	return unique


def _apply_dimensions(doc, project, proposal, batch):
	changes = 0
	if doc.get("project") != project:
		changes += 1
	updates = {}
	if doc.get("project") != project:
		updates["project"] = project
	if doc.meta.has_field("garage_vehicle") and not doc.get("garage_vehicle"):
		updates["garage_vehicle"] = proposal.get("vehicle")
		changes += 1
	if doc.meta.has_field("garage_billing_type") and not doc.get("garage_billing_type"):
		updates["garage_billing_type"] = _billing_type(doc)
		changes += 1
	if updates:
		frappe.db.set_value(doc.doctype, doc.name, updates, update_modified=False)
	changes += _tag_items(doc.doctype, doc.name, project)
	return changes


def _tag_items(doctype, name, project):
	child = ITEM_TABLE.get(doctype)
	if not child:
		return 0
	result = frappe.db.sql(
		f"UPDATE `tab{child}` SET project=%s WHERE parent=%s AND IFNULL(project,'')<>%s",
		(project, name, project),
	)
	return _rowcount(result)


def _create_project(item, proposal):
	settings = frappe.get_single("Garage Settings")
	project = frappe.new_doc("Project")
	project.project_name = make_project_name(
		proposal.get("vehicle"), proposal.get("customer"), proposal.get("received_on")
	)
	project.project_type = settings.project_type or "Vehicle Repair"
	project.company = proposal.get("company") or settings.company
	project.customer = proposal.get("customer")
	project.garage_vehicle = proposal.get("vehicle")
	project.received_on = proposal.get("received_on")
	project.stage_changed_on = proposal.get("received_on") or now_datetime()
	project.is_backfilled = 1
	project.backfill_note = f"Backfilled: {item.source_doctype}:{item.source_name}"
	project.percent_complete_method = "Manual"
	if proposal.get("still_in_garage"):
		project.garage_stage = proposal.get("stage") if proposal.get("stage") in STAGES else "Approved"
		project.status = "Open"
		project.job_closed = 0
	else:
		project.garage_stage = "Delivered"
		project.status = "Completed"
		project.percent_complete = 100
		project.delivered_on = proposal.get("delivered_on")
		project.job_closed = 1
	project.insert()
	return project.name


def _repost_gl(doc, changes):
	if not changes or doc.doctype not in ("Sales Invoice", "Purchase Invoice"):
		return ""
	if doc.docstatus != 1:
		return ""
	try:
		ral = frappe.new_doc("Repost Accounting Ledger")
		ral.company = doc.company
		ral.append("vouchers", {"voucher_type": doc.doctype, "voucher_no": doc.name})
		ral.insert()
		ral.submit()
		return "reposted"
	except Exception as exc:
		return f"warning: GL repost failed: {str(exc)[:200]}"


def _tag_sle(batch, doc, project):
	if not cint(batch.tag_sle):
		pending = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM `tabStock Ledger Entry`
			WHERE voucher_no = %s AND IFNULL(project, '') = ''
			""",
			doc.name,
		)[0][0]
		return f"warning: {pending} SLE rows left unassigned" if pending else ""
	try:
		count = frappe.db.sql(
			"""
			UPDATE `tabStock Ledger Entry`
			SET project = %s
			WHERE voucher_no = %s AND IFNULL(project, '') = ''
			""",
			(project, doc.name),
		)
		return f"tagged {_rowcount(count)} rows"
	except Exception as exc:
		return f"warning: SLE tagging failed: {str(exc)[:200]}"


def _fingerprint(doctype, name, modified=None):
	meta = frappe.get_meta(doctype)
	fields = ["name", "docstatus", "modified"]
	for field in ("customer", "party_name", "garage_vehicle", "company", "project"):
		if meta.has_field(field):
			fields.append(field)
	row = frappe.db.get_value(doctype, name, fields, as_dict=True) or {}
	row["item_projects"] = _item_projects(doctype, name)
	return hashlib.sha256(
		json.dumps(row, sort_keys=True, default=str).encode()
	).hexdigest()


def _item_projects(doctype, name):
	child = ITEM_TABLE.get(doctype)
	if not child:
		return []
	return frappe.get_all(child, filters={"parent": name}, pluck="project")


def _mixed_project(header_project, item_projects):
	values = {p for p in item_projects if p}
	if header_project:
		values.add(header_project)
	return len(values) > 1


def _proposal_hash(items):
	payload = [frappe.parse_json(item["proposed_json"]) for item in items]
	return hashlib.sha256(
		json.dumps(payload, sort_keys=True, default=str).encode()
	).hexdigest()


def _orders(filters):
	conditions = [
		"so.docstatus = 1",
		"(IFNULL(so.project,'') = '' OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi WHERE soi.parent = so.name AND IFNULL(soi.project,'') = '')"
		" OR EXISTS (SELECT 1 FROM `tabSales Order Item` soi WHERE soi.parent = so.name AND IFNULL(soi.project,'') <> '' AND IFNULL(soi.project,'') <> IFNULL(so.project,'')))",
	]
	values = {}
	if filters.get("customer"):
		conditions.append("so.customer = %(customer)s")
		values["customer"] = filters["customer"]
	if filters.get("garage_vehicle"):
		conditions.append("so.garage_vehicle = %(vehicle)s")
		values["vehicle"] = filters["garage_vehicle"]
	if filters.get("company"):
		conditions.append("so.company = %(company)s")
		values["company"] = filters["company"]
	return frappe.db.sql(
		f"SELECT so.name, so.customer, so.garage_vehicle, so.company, so.transaction_date, so.project, so.modified "
		f"FROM `tabSales Order` so WHERE {' AND '.join(conditions)} ORDER BY so.transaction_date",
		values,
		as_dict=True,
	)


def _direct_invoices(grouped_invoices, filters):
	conditions = [
		"si.docstatus = 1",
		"(IFNULL(si.project,'') = '' OR EXISTS (SELECT 1 FROM `tabSales Invoice Item` sii WHERE sii.parent = si.name AND IFNULL(sii.project,'') = ''))",
	]
	values = {}
	if filters.get("customer"):
		conditions.append("si.customer = %(customer)s")
		values["customer"] = filters["customer"]
	if filters.get("garage_vehicle"):
		conditions.append("si.garage_vehicle = %(vehicle)s")
		values["vehicle"] = filters["garage_vehicle"]
	if filters.get("company"):
		conditions.append("si.company = %(company)s")
		values["company"] = filters["company"]
	rows = frappe.db.sql(
		f"SELECT si.name, si.customer, si.garage_vehicle, si.company, si.posting_date, si.project, si.modified "
		f"FROM `tabSales Invoice` si WHERE {' AND '.join(conditions)} ORDER BY si.posting_date",
		values,
		as_dict=True,
	)
	return [row for row in rows if row.name not in grouped_invoices]


def _invoices_for_order(order, filters):
	parents = frappe.get_all(
		"Sales Invoice Item",
		filters={"docstatus": 1, "sales_order": order},
		pluck="parent",
		distinct=True,
	)
	if not parents:
		return []
	filters2 = {"name": ["in", parents], "docstatus": 1}
	if filters.get("customer"):
		filters2["customer"] = filters["customer"]
	return frappe.get_all("Sales Invoice", filters=filters2, pluck="name")


def _payments_for_invoices(invoices):
	if not invoices:
		return []
	parents = frappe.get_all(
		"Payment Entry Reference",
		filters={
			"parenttype": "Payment Entry",
			"reference_doctype": "Sales Invoice",
			"reference_name": ["in", invoices],
		},
		pluck="parent",
		distinct=True,
	)
	if not parents:
		return []
	return frappe.get_all(
		"Payment Entry",
		filters={"name": ["in", parents], "docstatus": 1, "payment_type": "Receive"},
		pluck="name",
	)


def _delivery_notes_for_order(order):
	return frappe.get_all(
		"Delivery Note Item",
		filters={"docstatus": 1, "against_sales_order": order},
		pluck="parent",
		distinct=True,
	)


def _orphan_quotations(grouped_invoices, filters):
	conditions = ["q.docstatus = 1", "IFNULL(q.project,'') = ''"]
	values = {}
	if filters.get("customer"):
		conditions.append("q.party_name = %(customer)s")
		values["customer"] = filters["customer"]
	if filters.get("company"):
		conditions.append("q.company = %(company)s")
		values["company"] = filters["company"]
	if filters.get("garage_vehicle"):
		conditions.append("q.garage_vehicle = %(vehicle)s")
		values["vehicle"] = filters["garage_vehicle"]
	return frappe.db.sql(
		f"SELECT q.name FROM `tabQuotation` q WHERE {' AND '.join(conditions)}",
		values,
		as_dict=True,
	)


def _invoice_amount(invoices):
	if not invoices:
		return 0
	total = frappe.db.sql(
		"select coalesce(sum(grand_total),0) from `tabSales Invoice` where name in %s",
		(tuple(invoices),),
	)
	return flt(total[0][0])


def _resolve_vehicle(customer, vehicle, infer):
	if vehicle:
		return vehicle
	if not infer or not customer:
		return None
	vehicles = frappe.get_all("Garage Vehicle", filters={"customer": customer}, pluck="name")
	return vehicles[0] if len(vehicles) == 1 else None


def _rowcount(result):
	if isinstance(result, int):
		return result
	if isinstance(result, (tuple, list)) and result:
		return int(result[0] or 0)
	return 0


def _billing_type(doc):
	for item in doc.get("items") or []:
		if item.get("item_code") == "Check-up Fee":
			return "Check-up Fee"
	return "Repair"
