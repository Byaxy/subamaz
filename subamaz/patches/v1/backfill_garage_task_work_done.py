import frappe


def execute():
	for name in frappe.get_all(
		"Task",
		filters={
			"garage_task": 1,
			"status": "Completed",
			"garage_work_done": ["in", ["", None]],
		},
		pluck="name",
	):
		task = frappe.get_doc("Task", name)
		rows = frappe.get_all(
			"Garage Work Item",
			filters={"parent": task.project, "task": task.name},
			pluck="description",
		)
		text = "; ".join(
			dict.fromkeys(
				row.strip() for row in rows if row and row.strip()
			)
		)
		frappe.db.set_value(
			"Task",
			task.name,
			"garage_work_done",
			text or "Completed work items",
			update_modified=False,
		)
