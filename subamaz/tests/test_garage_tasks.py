# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import frappe
from frappe.utils import nowdate

from subamaz.api.garage import (
	add_task,
	approve,
	check_in,
	get_project_tasks,
	log_time,
	make_quotation,
	save_work_items,
	send_quotation,
	start_work,
	work_done,
)
from subamaz.testing import SubamazTestCase


class TestGarageTasks(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Tasks {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"TK-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()

	def _user(self, role):
		suffix = frappe.generate_hash(length=6)
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": f"task.{frappe.scrub(role)}.{suffix}@example.com",
				"first_name": role,
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)

	def _employee(self, user=None):
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Task Tech {frappe.generate_hash(length=4)}",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": "SubaMaz",
				"user_id": user,
			}
		).insert(ignore_permissions=True).name

	def _approved_job(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 100}]
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		return project

	def _task(self, project):
		name = frappe.db.get_value(
			"Task", {"project": project, "garage_task": 1}, "name"
		)
		return frappe.get_doc("Task", name)

	def test_start_work_assigns_multiple_technicians(self):
		project = self._approved_job()
		tech_a = self._employee()
		tech_b = self._employee()
		start_work(
			project,
			technicians=[
				{"employee": tech_a, "primary": 1},
				{"employee": tech_b},
			],
		)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(len(doc.garage_technicians), 2)
		self.assertEqual(doc.technician, tech_a)
		task = self._task(project)
		self.assertEqual(task.garage_primary_technician, tech_a)
		self.assertEqual(len(task.garage_technicians), 2)

	def test_technician_task_status_transitions_and_assignment_guard(self):
		project = self._approved_job()
		tech_user = self._user("Garage Technician")
		tech = self._employee(tech_user.name)
		other_user = self._user("Garage Technician")
		self._employee(other_user.name)
		start_work(project, technician=tech)
		task = self._task(project)

		frappe.set_user(tech_user.name)
		try:
			task.status = "Working"
			task.save()
			task.status = "Completed"
			self.assertRaises(frappe.ValidationError, task.save)
			task.reload()
			task.garage_work_done = "Replaced the front pads"
			task.status = "Completed"
			task.save()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Task", task.name, "status"), "Completed"
		)
		self.assertTrue(
			frappe.db.get_value(
				"Garage Work Item", {"parent": project, "task": task.name}, "done"
			)
		)

		other_task = self._task(project)
		frappe.set_user(other_user.name)
		try:
			other_task.status = "Working"
			self.assertRaises(frappe.PermissionError, other_task.save)
		finally:
			frappe.set_user("Administrator")

	def test_qc_required_task_needs_review(self):
		project = self._approved_job()
		tech_user = self._user("Garage Technician")
		tech = self._employee(tech_user.name)
		start_work(project, technician=tech)
		task = self._task(project)
		frappe.db.set_value("Task", task.name, "garage_qc_required", 1)
		task.reload()
		frappe.set_user(tech_user.name)
		try:
			task.status = "Working"
			task.save()
			task.status = "Pending Review"
			task.save()
			task.status = "Completed"
			self.assertRaises(frappe.ValidationError, task.save)
		finally:
			frappe.set_user("Administrator")

	def test_work_done_requires_all_tasks_completed(self):
		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		self.assertRaises(frappe.ValidationError, work_done, project)
		task = self._task(project)
		task.status = "Working"
		task.save()
		task.garage_work_done = "Road test and final check"
		task.status = "Completed"
		task.save()
		work_done(project)
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Quality Check"
		)

	def test_manual_task_creation(self):
		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		name = add_task(
			project,
			subject="Road test",
			description="Verify brake noise is gone",
			technicians=[{"employee": tech, "primary": 1}],
			planned_hours=1,
			qc_required=1,
		)["task"]
		task = frappe.get_doc("Task", name)
		self.assertEqual(task.garage_task, 1)
		self.assertEqual(task.garage_vehicle, self.vehicle.name)
		self.assertEqual(task.garage_qc_required, 1)
		self.assertTrue(task.garage_technicians)

	def test_log_time_resolves_assigned_employee_and_blocks_others(self):
		project = self._approved_job()
		tech_user = self._user("Garage Technician")
		tech = self._employee(tech_user.name)
		other_user = self._user("Garage Technician")
		self._employee(other_user.name)
		start_work(project, technician=tech)
		task = self._task(project)

		frappe.set_user(tech_user.name)
		try:
			name = log_time(project, task.name, hours=1)["timesheet"]
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Timesheet", name, "employee"), tech
		)

		frappe.set_user(other_user.name)
		try:
			self.assertRaises(
				frappe.PermissionError,
				log_time,
				project,
				task.name,
				hours=1,
			)
		finally:
			frappe.set_user("Administrator")

	def test_manager_without_employee_falls_back_to_task_technician(self):
		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		task = self._task(project)
		manager = self._user("Garage Manager")
		frappe.set_user(manager.name)
		try:
			name = log_time(project, task.name, hours=1)["timesheet"]
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Timesheet", name, "employee"), tech
		)

	def test_garage_tasks_kanban_board(self):
		self.assertTrue(frappe.db.exists("Kanban Board", "Garage Tasks"))
		board = frappe.get_doc("Kanban Board", "Garage Tasks")
		self.assertEqual(board.reference_doctype, "Task")
		self.assertEqual(board.field_name, "status")
		self.assertIn("garage_task", board.filters)
		self.assertEqual(
			[row.column_name for row in board.columns],
			["Open", "Working", "Pending Review", "Completed", "Cancelled"],
		)
		project = self._approved_job()
		start_work(project, technician=self._employee())
		self.assertTrue(get_project_tasks(project))


	def test_extra_work_creates_task_after_approval(self):
		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		quotation = make_quotation(
			project,
			items=[{"item_code": "Labour", "qty": 1, "rate": 50}],
			billing_type="Extra Work",
		)["quotation"]
		send_quotation(quotation)
		approve(quotation, method="Phone", approved_by_name="Advisor")
		tasks = frappe.get_all(
			"Task", filters={"project": project, "garage_task": 1}, pluck="name"
		)
		self.assertEqual(len(tasks), 2)

	def test_work_done_autofills_work_done_note(self):
		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		doc = frappe.get_doc("Project", project)
		save_work_items(
			project, work_items=[{"name": row.name, "done": 1} for row in doc.work_items]
		)
		work_done(project)
		task = self._task(project)
		self.assertTrue(task.garage_work_done)

	def test_handover_blocks_open_tasks(self):
		from subamaz.garage.credits import task_blockers

		project = self._approved_job()
		tech = self._employee()
		start_work(project, technician=tech)
		doc = frappe.get_doc("Project", project)
		self.assertTrue(task_blockers(doc, "Repaired"))
		task = self._task(project)
		task.status = "Working"
		task.save()
		task.garage_work_done = "Completed repair"
		task.status = "Completed"
		task.save()
		self.assertFalse(task_blockers(doc, "Repaired"))
