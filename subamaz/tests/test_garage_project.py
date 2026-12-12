import frappe
from frappe.utils import now_datetime, nowdate

from subamaz.garage.project import make_project_name, set_stage
from subamaz.garage.transitions import action
from subamaz.subamaz.doctype.expense._test_helpers import ExpenseTestCase
from subamaz.testing import SubamazTestCase


class TestGarageProject(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Project {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"GP-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()

	def _make_project(self, **overrides):
		args = {
			"doctype": "Project",
			"project_name": f"Job {frappe.generate_hash(length=8)}",
			"garage_vehicle": self.vehicle.name,
			"customer": self.customer.name,
			"garage_stage": "Received",
			"received_on": now_datetime(),
		}
		args.update(overrides)
		return frappe.get_doc(args).insert()

	def test_defaults(self):
		project = self._make_project()
		self.assertEqual(project.project_type, "Vehicle Repair")
		self.assertEqual(project.company, "SubaMaz")
		self.assertEqual(project.percent_complete_method, "Manual")
		self.assertEqual(project.naming_series, "JOB-.YYYY.-.####")
		self.assertEqual(project.garage_stage, "Received")
		self.assertIsNotNone(project.received_on)

	def test_project_name_suffix(self):
		first = make_project_name(self.vehicle.name, self.customer.name, nowdate())
		self._make_project(project_name=first)
		second = make_project_name(self.vehicle.name, self.customer.name, nowdate())
		self.assertTrue(second.endswith("#2"), second)

	def test_garage_job_requires_vehicle(self):
		doc = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Job {frappe.generate_hash(length=8)}",
				"project_type": "Vehicle Repair",
				"garage_stage": "Received",
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_stage_guard_rejects_direct_change(self):
		project = self._make_project()
		project.garage_stage = "Check-up"
		self.assertRaises(frappe.ValidationError, project.save)

	def test_set_stage_allows_valid_transition(self):
		project = self._make_project()
		set_stage(project, "Check-up")
		project.reload()
		self.assertEqual(project.garage_stage, "Check-up")

	def test_set_stage_rejects_illegal_transition(self):
		project = self._make_project()
		self.assertRaises(frappe.ValidationError, set_stage, project, "Ready")

	def test_active_project_set_and_cleared(self):
		project = self._make_project()
		self.assertEqual(
			frappe.db.get_value("Garage Vehicle", self.vehicle.name, "active_project"),
			project.name,
		)
		with action():
			project.status = "Completed"
			project.save()
		self.assertFalse(
			frappe.db.get_value("Garage Vehicle", self.vehicle.name, "active_project")
		)

	def test_rework_requires_completed_same_vehicle(self):
		project = self._make_project()
		rework = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Rework {frappe.generate_hash(length=8)}",
				"garage_vehicle": self.vehicle.name,
				"customer": self.customer.name,
				"garage_stage": "Received",
				"visit_type": "Rework",
				"rework_of": project.name,
				"received_on": now_datetime(),
			}
		)
		self.assertRaises(frappe.ValidationError, rework.insert)
		with action():
			project.status = "Completed"
			project.save()
		rework.insert()

	def test_sales_invoice_updates_payment_summary(self):
		project = self._make_project()
		invoice = self._make_invoice(project)
		project.reload()
		self.assertEqual(project.total_outstanding_amount, invoice.grand_total)
		self.assertEqual(project.payment_status, "Unpaid")
		invoice.cancel()
		project.reload()
		self.assertEqual(project.total_outstanding_amount, 0)
		self.assertEqual(project.payment_status, "Unpaid")


	def test_ordinary_project_has_no_garage_state(self):
		doc = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Ordinary {frappe.generate_hash(length=8)}",
			}
		).insert()
		self.assertFalse(doc.garage_stage)
		self.assertNotEqual(doc.project_type, "Vehicle Repair")
		doc.status = "Completed"
		doc.save()
		self.assertEqual(doc.status, "Completed")
		doc.delete()

	def test_direct_state_edit_is_blocked(self):
		project = self._make_project()
		project.status = "Completed"
		self.assertRaises(frappe.ValidationError, project.save)
		project.reload()
		project.percent_complete = 100
		self.assertRaises(frappe.ValidationError, project.save)

	def test_vehicle_customer_cannot_change_with_open_job(self):
		self._make_project()
		self.vehicle.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Other {frappe.generate_hash(length=5)}"}
		).insert().name
		self.assertRaises(frappe.ValidationError, self.vehicle.save)

	def _make_invoice(self, project):
		currency = frappe.db.get_value("Company", project.company, "default_currency")
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = project.company
		invoice.customer = self.customer.name
		invoice.project = project.name
		invoice.garage_vehicle = self.vehicle.name
		invoice.currency = currency
		invoice.conversion_rate = 1
		invoice.price_list_currency = currency
		invoice.plc_conversion_rate = 1
		invoice.append("items", {"item_code": "Labour", "qty": 1, "rate": 100})
		invoice.insert()
		return invoice.submit()


class TestGarageExpense(ExpenseTestCase):
	def setUp(self):
		super().setUp()
		# Garage jobs are forced to the garage company, so post the expense there too.
		self.company = "SubaMaz"
		self.currency = "UGX"
		self.expense_account = "Administrative Expenses - SM"
		self.cost_center = "Main - SM"
		self._ensure_cash_mode()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Expense {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"GE-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
			}
		).insert()

	def test_direct_expense_posts_project_and_direct_cost(self):
		project = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"Job {frappe.generate_hash(length=8)}",
				"garage_vehicle": self.vehicle.name,
				"customer": self.customer.name,
				"company": self.company,
				"garage_stage": "Received",
				"received_on": now_datetime(),
			}
		).insert()
		category = self.make_category(self.expense_account)
		expense = self.make_expense(
			expense_category=category.name, project=project.name, amount=250
		).insert()
		expense.submit()

		journal = frappe.get_doc("Journal Entry", expense.journal_entry)
		self.assertTrue(journal.accounts)
		for row in journal.accounts:
			self.assertEqual(row.project, project.name)

		project.reload()
		self.assertEqual(project.other_direct_cost, 250)
		self.assertEqual(project.job_profit, project.gross_margin - 250)
