import frappe
from frappe.utils import now_datetime

from subamaz.api.print import checkup_signed, gate_pass_allowed, get_manager_signature
from subamaz.testing import SubamazTestCase


class TestGaragePrint(SubamazTestCase):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=5)
		self.customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"Garage Print {suffix}"}
		).insert()
		self.vehicle = frappe.get_doc(
			{
				"doctype": "Garage Vehicle",
				"registration_number": f"PR-{suffix}",
				"vin": frappe.generate_hash(length=17),
				"customer": self.customer.name,
			}
		).insert()

	def _project(self, stage="In Repair", **overrides):
		args = {
			"doctype": "Project",
			"project_name": f"Print Job {frappe.generate_hash(length=8)}",
			"garage_vehicle": self.vehicle.name,
			"customer": self.customer.name,
			"garage_stage": stage,
			"received_on": now_datetime(),
		}
		args.update(overrides)
		return frappe.get_doc(args).insert()

	def test_print_formats_exist(self):
		for name in ("Garage Job Card", "Garage Check-up Report", "Garage Gate Pass"):
			self.assertTrue(frappe.db.exists("Print Format", name), name)
			self.assertEqual(frappe.db.get_value("Print Format", name, "doc_type"), "Project")

	def test_job_card_lists_work_without_prices(self):
		project = self._project()
		project.append(
			"work_items",
			{"qty": 2, "description": "Replace brake pads", "kind": "Part", "done": 1},
		)
		project.save()
		html = frappe.get_print("Project", project.name, print_format="Garage Job Card")
		self.assertIn("JOB CARD", html)
		self.assertIn("Replace brake pads", html)
		self.assertIn("Customer Instructions", html)
		self.assertNotIn("AMOUNT", html)
		self.assertNotIn("RATE", html)

	def test_checkup_report_shows_findings_and_signature_state(self):
		project = self._project(stage="Check-up")
		project.append(
			"findings",
			{"finding": "Worn brake pads", "found_by": "Inspection", "urgency": "Now"},
		)
		project.save()
		html = frappe.get_print("Project", project.name, print_format="Garage Check-up Report")
		self.assertIn("CHECK-UP REPORT", html)
		self.assertIn("Worn brake pads", html)
		self.assertIn("Not signed", html)

		project.diagnosis_summary = "Front pads need replacement."
		project.save()
		html = frappe.get_print("Project", project.name, print_format="Garage Check-up Report")
		self.assertNotIn("Not signed", html)
		self.assertNotIn("Customer Signature", html)
		self.assertIn("Front pads need replacement.", html)

	def test_checkup_signed_helper(self):
		project = self._project()
		self.assertFalse(checkup_signed(project))
		project.diagnosis_summary = "Done"
		self.assertTrue(checkup_signed(project))

	def test_gate_pass_blocked_until_handover(self):
		project = self._project()
		self.assertFalse(gate_pass_allowed(project.name))
		html = frappe.get_print("Project", project.name, print_format="Garage Gate Pass")
		self.assertIn("NOT VALID", html)

	def test_gate_pass_valid_after_handover(self):
		frappe.db.set_single_value("Garage Settings", "gate_pass_note", "Goods checked by the customer.")
		project = self._project(
			stage="Delivered",
			status="Completed",
			job_closed=1,
			delivered_on=now_datetime(),
			odometer_out=1500,
			job_outcome="Repaired",
			delivered_to="Owner",
		)
		self.assertTrue(gate_pass_allowed(project.name))
		html = frappe.get_print("Project", project.name, print_format="Garage Gate Pass")
		self.assertNotIn("NOT VALID", html)
		self.assertIn("GATE PASS", html)
		self.assertIn("Goods checked by the customer.", html)
		self.assertNotIn("Customer Signature", html)

	def test_manager_signature_blank_without_file(self):
		frappe.db.set_single_value("Garage Settings", "manager_signature", None)
		self.assertEqual(get_manager_signature(), "")

	def test_kanban_board_and_drag_rejected(self):
		board = frappe.get_doc("Kanban Board", "Garage Jobs")
		self.assertEqual(board.reference_doctype, "Project")
		self.assertEqual(board.field_name, "garage_stage")
		self.assertIn("Vehicle Repair", board.filters)

		project = self._project(stage="Received")
		from frappe.client import set_value

		self.assertRaises(
			frappe.ValidationError,
			set_value,
			"Project",
			project.name,
			"garage_stage",
			"Ready",
		)
