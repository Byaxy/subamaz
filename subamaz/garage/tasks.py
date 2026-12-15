import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, nowdate

from subamaz.garage import permissions

REVIEW_ROLES = (
	"Garage Supervisor",
	"Garage Service Advisor",
	"Garage Inspector",
	"Garage Manager",
	"System Manager",
)
TECHNICIAN_ROLE = "Garage Technician"
CLOSED_STATUSES = ("Completed", "Cancelled")
ALLOWED = {
	"Open": {"Working", "Cancelled"},
	"Working": {"Pending Review", "Completed", "Open", "Cancelled"},
	"Pending Review": {"Completed", "Working", "Cancelled"},
	"Completed": {"Working", "Pending Review"},
	"Cancelled": {"Open"},
}


def prepare_task(task, project_doc, qc_required=0):
	task.garage_task = 1
	task.project = project_doc.name
	task.garage_vehicle = project_doc.get("garage_vehicle")
	task.garage_qc_required = qc_required
	if not task.status:
		task.status = "Open"
	team = project_team(project_doc)
	if not task.garage_technicians and team:
		for row in team:
			task.append("garage_technicians", row)
	if not task.garage_primary_technician:
		task.garage_primary_technician = _team_primary(team) or project_doc.get("technician")
	_sync_users(task)
	return task


def validate_task(doc, method=None):
	if not cint(doc.get("garage_task")):
		return
	_sync_users(doc)
	before = doc.get_doc_before_save()
	old = (before.status if before else None) or "Open"
	new = doc.status
	if old == new:
		if new == "Completed" and not doc.completed_on:
			doc.completed_on = nowdate()
			doc.completed_by = frappe.session.user
		return
	_validate_transition(doc, old, new)
	if new == "Completed":
		_ensure_work_done(doc)
		doc.completed_on = nowdate()
		doc.completed_by = frappe.session.user
	elif old == "Completed":
		doc.completed_on = None
		doc.completed_by = None
	_sync_work_items(doc, 1 if new == "Completed" else 0)


def project_team(project_doc):
	rows = [
		{
			"employee": row.employee,
			"user": frappe.db.get_value("Employee", row.employee, "user_id"),
			"primary": cint(row.primary),
			"planned_hours": flt(row.planned_hours),
		}
		for row in project_doc.get("garage_technicians") or []
	]
	if not rows and project_doc.get("technician"):
		rows = [
			{
				"employee": project_doc.technician,
				"user": frappe.db.get_value("Employee", project_doc.technician, "user_id"),
				"primary": 1,
				"planned_hours": 0,
			}
		]
	return rows


def set_project_team(project_doc, rows, primary=None):
	clean = []
	for row in rows or []:
		employee = row.get("employee") if isinstance(row, dict) else row
		if not employee or not frappe.db.exists("Employee", employee):
			continue
		clean.append(
			{
				"employee": employee,
				"user": frappe.db.get_value("Employee", employee, "user_id"),
				"primary": cint(row.get("primary")) if isinstance(row, dict) else 0,
				"planned_hours": flt(row.get("planned_hours")) if isinstance(row, dict) else 0,
			}
		)
	if not clean:
		return
	if not any(row["primary"] for row in clean):
		for row in clean:
			if row["employee"] == (primary or project_doc.get("technician")):
				row["primary"] = 1
				break
		else:
			clean[0]["primary"] = 1
	primary_row = next(row for row in clean if row["primary"])
	project_doc.set("garage_technicians", [])
	for row in clean:
		project_doc.append("garage_technicians", row)
	project_doc.technician = primary_row["employee"]


def sync_tasks_team(project_doc):
	for name in frappe.get_all(
		"Task",
		filters={"project": project_doc.name, "garage_task": 1},
		pluck="name",
	):
		task = frappe.get_doc("Task", name)
		changed = False
		if not task.garage_technicians:
			for row in project_team(project_doc):
				task.append("garage_technicians", row)
			changed = True
		if not task.garage_primary_technician:
			task.garage_primary_technician = project_doc.get("technician")
			changed = True
		if changed:
			task.save(ignore_permissions=True)


def add_manual_task(project, subject, description=None, technicians=None, planned_hours=None, qc_required=0):
	permissions.require(
		"Garage Manager",
		"Garage Service Advisor",
		"Garage Supervisor",
		"System Manager",
	)
	if not subject:
		frappe.throw(_("Add a task subject."))
	project_doc = frappe.get_doc("Project", project)
	task = frappe.new_doc("Task")
	task.subject = subject
	task.description = description
	task.expected_time = flt(planned_hours)
	prepare_task(task, project_doc, qc_required=cint(qc_required))
	if technicians:
		task.set("garage_technicians", [])
		set_task_technicians(task, technicians)
	task.insert()
	return task.name


def set_task_technicians(task, rows):
	for row in rows or []:
		employee = row.get("employee") if isinstance(row, dict) else row
		if not employee or not frappe.db.exists("Employee", employee):
			continue
		task.append(
			"garage_technicians",
			{
				"employee": employee,
				"user": frappe.db.get_value("Employee", employee, "user_id"),
				"primary": cint(row.get("primary")) if isinstance(row, dict) else 0,
				"planned_hours": flt(row.get("planned_hours")) if isinstance(row, dict) else 0,
			},
		)
	if task.garage_technicians and not task.garage_primary_technician:
		task.garage_primary_technician = task.garage_technicians[0].employee


def project_tasks(project):
	rows = frappe.get_all(
		"Task",
		filters={"project": project, "garage_task": 1},
		fields=[
			"name",
			"subject",
			"status",
			"garage_primary_technician",
			"garage_work_done",
			"expected_time",
			"actual_time",
		],
		order_by="creation asc",
	)
	for row in rows:
		row["technicians"] = frappe.get_all(
			"Garage Task Technician",
			filters={"parent": row.name},
			pluck="employee",
		)
	return rows


def incomplete_tasks(project):
	return frappe.get_all(
		"Task",
		filters={
			"project": project,
			"garage_task": 1,
			"status": ["not in", list(CLOSED_STATUSES)],
		},
		fields=["name", "subject", "status"],
		order_by="creation asc",
	)


def all_tasks_closed(project):
	return not incomplete_tasks(project)


def complete_tasks_for_done_work_items(project):
	rows = frappe.get_all(
		"Garage Work Item",
		filters={"parent": project, "done": 1, "task": ["!=", ""]},
		fields=["task"],
	)
	previous = frappe.flags.get("garage_task_auto_complete")
	frappe.flags["garage_task_auto_complete"] = True
	try:
		for row in rows:
			if not row.task or not frappe.db.exists("Task", row.task):
				continue
			task = frappe.get_doc("Task", row.task)
			if task.status in CLOSED_STATUSES:
				continue
			if not task.garage_work_done:
				task.garage_work_done = _work_item_summary(task) or _(
					"Completed work items"
				)
			if task.status == "Open":
				task.status = "Working"
				task.save(ignore_permissions=True)
			target = (
				"Pending Review" if cint(task.garage_qc_required) else "Completed"
			)
			if task.status == target:
				continue
			task.status = target
			task.save(ignore_permissions=True)
	finally:
		frappe.flags["garage_task_auto_complete"] = previous


def find_unlinked_template_task(project, so_item, used):
	for row in frappe.get_all(
		"Task",
		filters={
			"project": project,
			"garage_task": 1,
			"garage_template_item": ["!=", ""],
			"garage_sales_order_item": ["in", ["", None]],
			"status": ["in", ["Open", "Working", "Pending Review"]],
		},
		fields=["name", "garage_template_item"],
		order_by="creation asc",
	):
		if row.name in used or ":" not in (row.garage_template_item or ""):
			continue
		template, template_row = row.garage_template_item.split(":", 1)
		item_code = frappe.db.get_value(
			"Garage Service Template Operation",
			{"parent": template, "name": template_row},
			"item_code",
		)
		if item_code and item_code == so_item.item_code:
			return row.name
	return None


def link_template_task(task_name, project_doc, so_item):
	task = frappe.get_doc("Task", task_name)
	if task.garage_sales_order_item:
		return task.name
	task.garage_sales_order_item = so_item.name
	prepare_task(task, project_doc, qc_required=cint(task.garage_qc_required))
	task.save(ignore_permissions=True)
	return task.name


def reopen_completed_tasks(project, reason):
	names = frappe.get_all(
		"Task",
		filters={"project": project, "garage_task": 1, "status": "Completed"},
		pluck="name",
	)
	for name in names:
		doc = frappe.get_doc("Task", name)
		doc.status = "Working"
		doc.save(ignore_permissions=True)
		doc.add_comment("Comment", text=reason)
	return names


def task_query_conditions(user=None):
	user = user or frappe.session.user
	if _bypasses(user):
		return ""
	if TECHNICIAN_ROLE not in frappe.get_roles(user):
		return ""
	employee = permissions.employee_for_user(user)
	conditions = []
	if employee:
		escaped = frappe.db.escape(employee)
		conditions.append(f"`tabTask`.`garage_primary_technician` = {escaped}")
		conditions.append(
			f"`tabTask`.`project` in (select name from `tabProject` where technician = {escaped})"
		)
		conditions.append(
			"exists (select 1 from `tabGarage Task Technician` gtt "
			f"where gtt.parent = `tabTask`.`name` and gtt.employee = {escaped})"
		)
	conditions.append(
		f"`tabTask`.`_assign` like {frappe.db.escape('%' + user + '%')}"
	)
	return "(" + " or ".join(conditions) + ")"


def task_has_permission(doc, ptype="read", user=None):
	user = user or frappe.session.user
	if _bypasses(user):
		return True
	if TECHNICIAN_ROLE not in frappe.get_roles(user):
		return True
	if ptype in ("write", "delete", "submit", "cancel", "amend", "create"):
		return bool(cint(doc.get("garage_task")) and _is_assigned(doc, user))
	if cint(doc.get("garage_task")):
		return _is_assigned(doc, user)
	return True


def _ensure_work_done(doc):
	if doc.get("garage_work_done"):
		return
	if frappe.flags.get("garage_task_auto_complete"):
		doc.garage_work_done = _work_item_summary(doc) or _("Completed work items")
		return
	frappe.throw(_("Add what was done before completing this task."))


def _work_item_summary(task):
	rows = frappe.get_all(
		"Garage Work Item",
		filters={"parent": task.project, "task": task.name},
		pluck="description",
	)
	seen = []
	for row in rows:
		text = (row or "").strip()
		if text and text not in seen:
			seen.append(text)
	return "; ".join(seen)


def _validate_transition(doc, old, new):
	if new not in ALLOWED.get(old, set()):
		frappe.throw(_("Cannot move the task from {0} to {1}.").format(old, new))
	privileged = _bypasses() or permissions.has_any(REVIEW_ROLES)
	if privileged:
		return
	employee = permissions.employee_for_user()
	if not employee or not _is_assigned(doc, frappe.session.user):
		frappe.throw(_("This task is not assigned to you."), frappe.PermissionError)
	if cint(doc.get("garage_qc_required")):
		if old == "Working" and new == "Completed":
			frappe.throw(_("This task needs review before it can be completed."))
		allowed = {
			"Open": {"Working"},
			"Working": {"Pending Review"},
			"Pending Review": {"Working"},
		}
	else:
		allowed = {"Open": {"Working"}, "Working": {"Completed"}, "Pending Review": {"Working"}}
	if new not in allowed.get(old, set()):
		frappe.throw(_("You cannot move this task from {0} to {1}.").format(old, new))


def _is_assigned(doc, user):
	employee = permissions.employee_for_user(user)
	if not employee:
		return False
	if doc.get("garage_primary_technician") == employee:
		return True
	if doc.get("project") and frappe.db.get_value("Project", doc.project, "technician") == employee:
		return True
	return bool(
		frappe.db.exists(
			"Garage Task Technician",
			{"parent": doc.name, "employee": employee},
		)
	)


def _sync_users(task):
	for row in task.get("garage_technicians") or []:
		row.user = frappe.db.get_value("Employee", row.employee, "user_id")


def _sync_work_items(task, done):
	for name in frappe.get_all(
		"Garage Work Item",
		filters={"parent": task.project, "task": task.name},
		pluck="name",
	):
		frappe.db.set_value(
			"Garage Work Item", name, "done", cint(done), update_modified=False
		)


def _team_primary(team):
	for row in team:
		if cint(row.get("primary")):
			return row["employee"]
	return team[0]["employee"] if team else None


def _bypasses(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)
