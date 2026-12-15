import frappe
from frappe.permissions import add_permission, update_permission_property

from subamaz.patches.v1.add_garage_custom_fields import execute as sync_fields

BOARD = "Garage Tasks"
COLUMNS = [
	("Open", "Active"),
	("Working", "Active"),
	("Pending Review", "Active"),
	("Completed", "Active"),
	("Cancelled", "Archived"),
]


def execute():
	sync_fields()
	_ensure_board()
	_grant_task_write()
	_backfill_projects()
	_backfill_tasks()


def _ensure_board():
	if frappe.db.exists("Kanban Board", BOARD):
		board = frappe.get_doc("Kanban Board", BOARD)
	else:
		board = frappe.new_doc("Kanban Board")
		board.kanban_board_name = BOARD
	board.reference_doctype = "Task"
	board.field_name = "status"
	board.filters = frappe.as_json([["Task", "garage_task", "=", 1]])
	board.use_kanban_v2 = 1
	board.private = 0
	board.module = "Subamaz"
	board.set("columns", [])
	for order, (name, status) in enumerate(COLUMNS):
		board.append("columns", {"column_name": name, "status": status, "order": order})
	board.set("card_fields", [])
	for fieldname in (
		"subject",
		"project",
		"garage_vehicle",
		"garage_primary_technician",
		"priority",
		"expected_time",
	):
		board.append("card_fields", {"fieldname": fieldname})
	board.flags.ignore_permissions = True
	board.save() if not board.is_new() else board.insert(ignore_permissions=True)


def _grant_task_write():
	if not frappe.db.exists("Role", "Garage Technician"):
		return
	exists = frappe.db.exists(
		"Custom DocPerm",
		{"parent": "Task", "role": "Garage Technician", "permlevel": 0, "if_owner": 0},
	)
	if not exists:
		add_permission("Task", "Garage Technician", 0, "read")
	update_permission_property("Task", "Garage Technician", 0, "write", 1)


def _backfill_projects():
	for name in frappe.get_all(
		"Project", filters={"garage_vehicle": ["!=", ""]}, pluck="name"
	):
		project = frappe.get_doc("Project", name)
		if project.garage_technicians or not project.technician:
			continue
		project.append(
			"garage_technicians",
			{"employee": project.technician, "primary": 1},
		)
		project.flags.ignore_permissions = True
		project.save()


def _backfill_tasks():
	from subamaz.garage import tasks as garage_tasks

	for name in frappe.get_all(
		"Task",
		filters={"garage_task": 0, "project": ["in", _garage_projects()]},
		pluck="name",
	):
		task = frappe.get_doc("Task", name)
		project = frappe.get_doc("Project", task.project)
		task.garage_task = 1
		task.garage_vehicle = project.get("garage_vehicle")
		if not task.garage_primary_technician:
			task.garage_primary_technician = project.get("technician")
		if not task.garage_technicians:
			for row in garage_tasks.project_team(project):
				task.append("garage_technicians", row)
		task.flags.ignore_permissions = True
		task.save()
		target = _target_status(task, project)
		if target != task.status:
			frappe.db.set_value(
				"Task",
				task.name,
				{
					"status": target,
					"completed_on": frappe.utils.nowdate()
					if target == "Completed"
					else None,
					"completed_by": frappe.session.user
					if target == "Completed"
					else None,
				},
				update_modified=False,
			)
		if target == "Completed":
			frappe.db.sql(
				"UPDATE `tabGarage Work Item` SET done=1 WHERE parent=%s AND task=%s",
				(project.name, task.name),
			)


def _target_status(task, project):
	if task.status in ("Completed", "Cancelled"):
		return task.status
	if frappe.db.exists(
		"Garage Work Item", {"parent": project.name, "task": task.name, "done": 1}
	):
		return "Completed"
	if project.get("job_closed") or project.garage_stage in (
		"Quality Check",
		"Ready",
		"Delivered",
	):
		return "Completed"
	if project.garage_stage in ("In Repair",):
		return "Working"
	return "Open"


def _garage_projects():
	return frappe.get_all(
		"Project",
		filters={"garage_vehicle": ["!=", ""]},
		pluck="name",
	)
