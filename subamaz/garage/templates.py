import frappe
from frappe import _
from frappe.utils import cint, flt

from subamaz.garage import permissions


def apply_service_template(project, template_name):
	"""Prepare a draft Quotation, planned Tasks and inspection responses."""
	_require_template_access()
	project_doc = frappe.get_doc("Project", project)
	template = frappe.get_doc("Garage Service Template", template_name)
	existing = frappe.db.get_value(
		"Quotation", {"project": project_doc.name, "docstatus": 0}, "name"
	)
	if existing:
		return {"quotation": existing, "existing": True, "tasks": 0, "findings": 0}
	items = _template_items(template)
	billing_type = (
		"Repair"
		if project_doc.garage_stage in ("Received", "Check-up")
		else "Extra Work"
	)
	quotation = _build_quotation(project_doc, items, billing_type)
	quotation.insert()
	tasks = _create_tasks(project_doc, template)
	findings = _append_checklist(project_doc, template)
	return {
		"quotation": quotation.name,
		"tasks": tasks,
		"findings": findings,
	}


def apply_inspection_template(project, template_name):
	_require_template_access()
	project_doc = frappe.get_doc("Project", project)
	template = frappe.get_doc("Garage Inspection Template", template_name)
	created = 0
	for row in template.items:
		project_doc.append(
			"findings",
			{
				"checkpoint": row.checkpoint,
				"instructions": row.instructions,
				"reading_unit": row.reading_unit,
				"result": "Pending",
				"recommended_item": row.recommended_item,
				"recommended_part": row.recommended_part,
				"deferred_days": row.deferred_days,
				"template_item": f"{template.name}:{row.name or row.idx}",
			},
		)
		created += 1
	project_doc.save(ignore_permissions=True)
	return {"project": project_doc.name, "findings": created}


def add_findings_to_quotation(project, quotation, findings):
	_require_template_access()
	quotation_doc = frappe.get_doc("Quotation", quotation)
	if quotation_doc.docstatus != 0 or quotation_doc.project != project:
		frappe.throw(_("Add findings to a draft quotation on the same job."))
	added = 0
	for name in _rows(findings):
		finding = frappe.get_doc("Garage Finding", name)
		for item_code, label in (
			(finding.recommended_item, finding.checkpoint or finding.finding),
			(finding.recommended_part, finding.checkpoint or finding.finding),
		):
			if not item_code:
				continue
			quotation_doc.append(
				"items",
				{
					"item_code": item_code,
					"qty": 1,
					"rate": flt(frappe.db.get_value("Item", item_code, "standard_rate")),
					"description": label,
					"garage_source_finding": name,
				},
			)
			added += 1
	quotation_doc.save()
	return {"quotation": quotation_doc.name, "items": added}


def _template_items(template):
	items = []
	for row in template.operations:
		items.append(
			{
				"item_code": row.item_code,
				"qty": 1,
				"rate": row.default_rate,
				"description": row.description,
			}
		)
	for row in template.parts:
		items.append(
			{
				"item_code": row.item_code,
				"qty": row.qty,
				"description": row.item_code,
			}
		)
	if not items:
		frappe.throw(_("The service template has no operations or parts."))
	return items


def _create_tasks(project_doc, template):
	created = 0
	for row in template.operations:
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": frappe.db.get_value("Item", row.item_code, "item_name")
				or row.item_code,
				"project": project_doc.name,
				"description": row.description,
				"status": "Open",
				"expected_time": cint(row.planned_hours) or None,
			}
		)
		task.insert(ignore_permissions=True)
		created += 1
	return created


def _append_checklist(project_doc, template):
	created = 0
	for row in template.checklist:
		project_doc.append(
			"findings",
			{
				"checkpoint": row.instruction,
				"instructions": row.guidance,
				"result": "Pending",
				"template_item": f"{template.name}:{row.name or row.idx}",
			},
		)
		created += 1
	if created:
		project_doc.save(ignore_permissions=True)
	return created


def _require_template_access():
	permissions.require(
		"Garage Manager",
		"Garage Service Advisor",
		"Garage Supervisor",
		"System Manager",
	)


def _build_quotation(project_doc, items, billing_type):
	from subamaz.api.garage import _build_quotation as builder

	return builder(project_doc, items, billing_type)


def _rows(value):
	if not value:
		return []
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return list(value)
