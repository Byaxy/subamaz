from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, getdate, now_datetime

from subamaz.garage import permissions
from subamaz.garage import tasks as garage_tasks
from subamaz.garage.summary import refresh_project

LABOUR_ITEM = "Labour"
DEFAULT_ACTIVITY = "Garage Labour"


def ensure_tasks(project):
	"""Create one Task per approved Labour Sales Order row (idempotent)."""
	doc = project if hasattr(project, "doctype") else frappe.get_doc("Project", project)
	orders = frappe.get_all(
		"Sales Order",
		filters={"project": doc.name, "docstatus": 1},
		pluck="name",
	)
	created = 0
	used = set()
	for order in orders:
		for item in frappe.get_doc("Sales Order", order).items:
			if not _is_labour(item.item_code):
				continue
			if frappe.db.exists(
				"Task",
				{"project": doc.name, "garage_sales_order_item": item.name},
			):
				continue
			template_task = garage_tasks.find_unlinked_template_task(
				doc.name, item, used
			)
			if template_task:
				garage_tasks.link_template_task(template_task, doc, item)
				_link_work_item(doc.name, item.name, template_task)
				used.add(template_task)
				continue
			task = frappe.new_doc("Task")
			task.subject = item.item_name or item.description or _("Labour")
			task.description = item.description
			task.status = "Open"
			task.garage_sales_order_item = item.name
			garage_tasks.prepare_task(task, doc, qc_required=0)
			task.insert(ignore_permissions=True)
			_link_work_item(doc.name, item.name, task.name)
			created += 1
	return created


def log_time(
	project,
	task,
	employee=None,
	activity_type=None,
	hours=None,
	from_time=None,
	to_time=None,
	notes=None,
):
	"""Create a non-billable Timesheet draft for a Labour Task."""
	doc = frappe.get_doc("Project", project)
	task_doc = frappe.get_doc("Task", task)
	if task_doc.project != doc.name:
		frappe.throw(_("The Task does not belong to this job."))
	employee = employee or permissions.employee_for_user()
	if not employee and _can_choose_employee():
		employee = (
			task_doc.get("garage_primary_technician")
			or doc.get("technician")
		)
	if not employee:
		frappe.throw(
			_(
				"Your user is not linked to an Employee. Select a technician, "
				"or set your User ID on an Employee."
			)
		)
	_authorize_employee(employee)
	_authorize_task(task_doc, doc, employee)
	from_time, to_time, hours = _time_window(from_time, to_time, hours)
	timesheet = frappe.new_doc("Timesheet")
	timesheet.company = doc.company
	timesheet.employee = employee
	timesheet.start_date = getdate(from_time)
	timesheet.end_date = timesheet.start_date
	timesheet.append(
		"time_logs",
		{
			"activity_type": activity_type
			or frappe.db.get_single_value("Garage Settings", "activity_type")
			or DEFAULT_ACTIVITY,
			"from_time": from_time,
			"to_time": to_time,
			"hours": hours,
			"project": doc.name,
			"task": task,
			"is_billable": 0,
			"description": notes,
		},
	)
	timesheet.insert()
	return timesheet.name


def submit_timesheet(name):
	permissions.require("Garage Technician", "Garage Manager", "System Manager")
	timesheet = frappe.get_doc("Timesheet", name, for_update=True)
	_authorize_employee(timesheet.employee)
	if timesheet.docstatus != 0:
		frappe.throw(_("Only a draft Timesheet can be submitted."))
	timesheet.submit()
	return {"timesheet": timesheet.name}


def on_timesheet_change(doc, method=None):
	for project in {row.project for row in doc.time_logs or [] if row.project}:
		refresh_project(project)


def timesheet_query_conditions(user=None):
	return _employee_condition("`tabTimesheet`.`employee`", user)


def task_query_conditions(user=None):
	employee = permissions.employee_for_user(user)
	if _bypasses(user):
		return ""
	if not employee:
		return "1=0"
	return (
		"`tabTask`.`project` in (select name from `tabProject` "
		f"where technician = {frappe.db.escape(employee)})"
	)


def timesheet_has_permission(doc, ptype="read", user=None):
	if _bypasses(user):
		return True
	if "Garage Technician" not in frappe.get_roles(user):
		return None
	return doc.employee == permissions.employee_for_user(user)


def _employee_condition(column, user):
	if _bypasses(user):
		return ""
	if "Garage Technician" not in frappe.get_roles(user):
		return ""
	employee = permissions.employee_for_user(user)
	if not employee:
		return "1=0"
	return f"{column} = {frappe.db.escape(employee)}"


def _can_choose_employee():
	if frappe.session.user == "Administrator":
		return True
	return permissions.has_any(
		(
			"Garage Manager",
			"Garage Service Advisor",
			"Garage Supervisor",
			"System Manager",
		)
	)


def _authorize_task(task_doc, project_doc, employee):
	if not task_doc.get("garage_task"):
		return
	assigned = _assigned_employees(task_doc, project_doc)
	if assigned and employee not in assigned:
		frappe.throw(
			_("You can only log time against a task assigned to this technician."),
			frappe.PermissionError,
		)
	if not assigned and not _can_choose_employee():
		if project_doc.get("technician") != employee:
			frappe.throw(
				_("This task is not assigned to you."), frappe.PermissionError
			)


def _assigned_employees(task_doc, project_doc):
	rows = {
		row.employee
		for row in task_doc.get("garage_technicians") or []
		if row.employee
	}
	if task_doc.get("garage_primary_technician"):
		rows.add(task_doc.garage_primary_technician)
	if not rows and project_doc.get("technician"):
		rows.add(project_doc.technician)
	return rows


def _authorize_employee(employee):
	if _bypasses():
		return
	if "Garage Technician" in frappe.get_roles():
		if permissions.employee_for_user() != employee:
			frappe.throw(
				_("You can only log time against your own Employee record."),
				frappe.PermissionError,
			)


def _bypasses(user=None):
	user = user or frappe.session.user
	roles = frappe.get_roles(user)
	return user == "Administrator" or bool({"System Manager", "Garage Manager"} & set(roles))


def _time_window(from_time, to_time, hours):
	if from_time and to_time:
		start = get_datetime(from_time)
		end = get_datetime(to_time)
		hours = flt((end - start).total_seconds() / 3600, 2)
	elif hours:
		start = get_datetime(from_time) if from_time else now_datetime()
		end = start + timedelta(hours=flt(hours))
	else:
		frappe.throw(_("Enter hours or a start and end time."))
	if hours <= 0:
		frappe.throw(_("Logged time must be greater than zero."))
	return start, end, hours


def _is_labour(item_code):
	return item_code == LABOUR_ITEM


def _link_work_item(project, sales_order_item, task):
	name = frappe.db.get_value(
		"Garage Work Item",
		{"parent": project, "sales_order_item": sales_order_item},
		"name",
	)
	if name:
		frappe.db.set_value("Garage Work Item", name, "task", task, update_modified=False)
