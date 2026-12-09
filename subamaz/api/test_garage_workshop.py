import frappe
from frappe.utils import nowdate

from subamaz.api.garage import (
	approve,
	buy_part,
	check_in,
	extra_quotation,
	make_quotation,
	qc_fail,
	qc_pass,
	save_work_items,
	send_quotation,
	start_work,
	stop_job,
	work_done,
)
from subamaz.testing import SubamazTestCase


class TestGarageWorkshop(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.company = "SubaMaz"
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Workshop {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"GW-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
				"current_mileage": 1000,
			}
		).insert()
		self.technician = self._employee()
		self.supplier = self._supplier()
		self.stock_item = self._stock_item()
		self._ensure_job_part()

	def _employee(self):
		name = frappe.db.get_value("Employee", {}, "name")
		if name:
			return name
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "Garage Tech",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
				"status": "Active",
				"company": self.company,
			}
		).insert(ignore_permissions=True).name

	def _supplier(self):
		name = frappe.db.get_value("Supplier", {}, "name")
		if name:
			return name
		return frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": f"Garage Supplier {frappe.generate_hash(length=5)}",
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
			}
		).insert(ignore_permissions=True).name

	def _stock_item(self):
		code = f"_Test Garage Part {frappe.generate_hash(length=5)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": "Garage Part",
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"is_purchase_item": 1,
				"is_sales_item": 0,
			}
		).insert(ignore_permissions=True)
		return code

	def _ensure_job_part(self):
		if frappe.db.exists("Item", "Job Part"):
			return
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": "Job Part",
				"item_name": "Job Part",
				"item_group": "Garage Services",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_purchase_item": 1,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)

	def _approved_job(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		quotation = make_quotation(
			project,
			items=[{"item_code": "Labour", "qty": 1, "rate": 100}],
			billing_type="Repair",
		)["quotation"]
		send_quotation(quotation)
		order = approve(
			quotation, method="Phone", approved_by_name="Advisor"
		)["sales_order"]
		return project, quotation, order

	def _work_to_ready(self, project):
		start_work(project, technician=self.technician)
		self._complete_work(project)
		qc_pass(project)

	def _complete_work(self, project):
		project_doc = frappe.get_doc("Project", project)
		save_work_items(
			project,
			work_items=[{"name": row.name, "done": 1} for row in project_doc.work_items],
		)
		work_done(project)

	def test_start_work_seeds_work_items(self):
		project, _quotation, _order = self._approved_job()
		result = start_work(project, technician=self.technician)
		self.assertEqual(result["added"], 1)
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.garage_stage, "In Repair")
		self.assertEqual(doc.technician, self.technician)
		self.assertEqual(len(doc.work_items), 1)
		self.assertEqual(doc.work_items[0].kind, "Labour")
		self.assertTrue(doc.work_items[0].sales_order_item)
		self.assertEqual(doc.work_items[0].item, "Labour")

	def test_start_work_requires_sales_order(self):
		project = check_in(self.vehicle.name, odometer_in=1200)["project"]
		self.assertRaises(frappe.ValidationError, start_work, project)

	def test_work_done_requires_all_rows_done(self):
		project, _quotation, _order = self._approved_job()
		start_work(project, technician=self.technician)
		self.assertRaises(frappe.ValidationError, work_done, project)
		self._complete_work(project)
		self.assertEqual(
			frappe.db.get_value("Project", project, "garage_stage"), "Quality Check"
		)

	def test_qc_fail_then_pass(self):
		project, _quotation, _order = self._approved_job()
		start_work(project, technician=self.technician)
		self._complete_work(project)
		qc_fail(project, "Paint defect")
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.garage_stage, "In Repair")
		self.assertEqual(doc.qc_result, "Failed")
		self._complete_work(project)
		qc_pass(project)
		doc.reload()
		self.assertEqual(doc.garage_stage, "Ready")
		self.assertEqual(doc.qc_result, "Passed")
		self.assertEqual(doc.qc_by, frappe.session.user)

	def test_extra_quotation_keeps_stage(self):
		project, _quotation, _order = self._approved_job()
		start_work(project, technician=self.technician)
		extra = extra_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 50}]
		)["quotation"]
		self.assertEqual(frappe.db.get_value("Quotation", extra, "garage_billing_type"), "Extra Work")
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "In Repair")
		send_quotation(extra)
		approve(extra, method="Phone", approved_by_name="Advisor")
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "In Repair")
		orders = frappe.get_all(
			"Sales Order", filters={"project": project, "docstatus": 1}, pluck="name"
		)
		self.assertEqual(len(orders), 2)

	def test_extra_approved_while_ready_returns_to_repair(self):
		project, _quotation, _order = self._approved_job()
		self._work_to_ready(project)
		extra = extra_quotation(
			project, items=[{"item_code": "Labour", "qty": 1, "rate": 50}]
		)["quotation"]
		send_quotation(extra)
		approve(extra, method="Phone", approved_by_name="Advisor")
		doc = frappe.get_doc("Project", project)
		self.assertEqual(doc.garage_stage, "In Repair")
		self.assertEqual(doc.qc_result, "Pending")

	def test_buy_part_tags_project_on_header_and_rows(self):
		project, _quotation, _order = self._approved_job()
		purchase = buy_part(
			project,
			supplier=self.supplier,
			item_code="Job Part",
			qty=2,
			rate=75,
		)["purchase_invoice"]
		pi = frappe.get_doc("Purchase Invoice", purchase)
		self.assertEqual(pi.project, project)
		self.assertEqual(pi.items[0].project, project)
		self.assertEqual(pi.docstatus, 0)

	def test_buy_stock_part_with_update_stock(self):
		project, _quotation, _order = self._approved_job()
		purchase = buy_part(
			project,
			supplier=self.supplier,
			item_code=self.stock_item,
			qty=1,
			rate=200,
			update_stock=1,
			warehouse="Stores - SM",
		)["purchase_invoice"]
		pi = frappe.get_doc("Purchase Invoice", purchase)
		self.assertEqual(pi.update_stock, 1)
		self.assertEqual(pi.items[0].warehouse, "Stores - SM")
		self.assertEqual(pi.items[0].project, project)

	def test_stop_job_requires_manager(self):
		project, _quotation, _order = self._approved_job()
		user = self._create_user("Garage Service Advisor")
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, stop_job, project, "Customer stopped")
		finally:
			frappe.set_user("Administrator")
		stop_job(project, "Customer stopped")
		self.assertEqual(frappe.db.get_value("Project", project, "garage_stage"), "Ready")

	def _create_user(self, role):
		email = f"test.{frappe.scrub(role)}.workshop@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": role,
					"send_welcome_email": 0,
					"user_type": "System User",
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)
		return email
