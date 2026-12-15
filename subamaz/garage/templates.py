import frappe
from frappe import _
from frappe.utils import cint, flt

from subamaz.garage import permissions, quoting


def apply_service_template(project, template_name):
	"""Create or extend the one open draft Quotation for this job."""
	_require_template_access()
	project_doc = frappe.get_doc("Project", project)
	template = frappe.get_doc("Garage Service Template", template_name)
	billing_type = (
		"Repair"
		if project_doc.garage_stage in ("Received", "Check-up")
		else "Extra Work"
	)
	draft = quoting.open_draft(project_doc.name, billing_type)
	if draft:
		quotation = frappe.get_doc("Quotation", draft)
		if quotation.get("garage_service_template") == template.name:
			return {
				"quotation": draft,
				"existing": True,
				"items": 0,
				"tasks": 0,
				"findings": 0,
			}
		items = _append_template_items(quotation, project_doc, template)
		quotation.garage_service_template = template.name
		quotation.save()
	else:
		template_items = _template_items(template)
		quotation = _build_quotation(project_doc, template_items, billing_type)
		quotation.garage_service_template = template.name
		quotation.insert()
		items = len(template_items)
	tasks = _create_tasks(project_doc, template)
	findings = _append_checklist(project_doc, template)
	from subamaz.garage import labour as garage_labour

	garage_labour.ensure_tasks(project_doc)
	return {
		"quotation": quotation.name,
		"items": items,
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
	from subamaz.garage import tasks as garage_tasks

	created = 0
	for row in template.operations:
		marker = f"{template.name}:{row.name or row.idx}"
		if frappe.db.exists(
			"Task", {"project": project_doc.name, "garage_template_item": marker}
		):
			continue
		task = frappe.new_doc("Task")
		task.subject = (
			frappe.db.get_value("Item", row.item_code, "item_name") or row.item_code
		)
		task.description = row.description
		task.status = "Open"
		task.expected_time = cint(row.planned_hours) or None
		task.garage_template_item = marker
		garage_tasks.prepare_task(task, project_doc, qc_required=cint(row.qc_required))
		task.insert(ignore_permissions=True)
		created += 1
	return created


def _append_checklist(project_doc, template):
	created = 0
	existing = {
		row.template_item for row in project_doc.get("findings") or [] if row.template_item
	}
	for row in template.checklist:
		marker = f"{template.name}:{row.name or row.idx}"
		if marker in existing:
			continue
		project_doc.append(
			"findings",
			{
				"checkpoint": row.instruction,
				"instructions": row.guidance,
				"result": "Pending",
				"template_item": marker,
			},
		)
		created += 1
	if created:
		project_doc.save(ignore_permissions=True)
	return created


def _append_template_items(quotation, project_doc, template):
	from subamaz.api.garage import _quotation_row, _selling_price_list

	price_list = _selling_price_list(quotation.party_name or project_doc.customer)
	count = 0
	for row in _template_items(template):
		quotation.append("items", _quotation_row(row, project_doc, price_list))
		count += 1
	return count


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
