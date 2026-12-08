import frappe

from subamaz.testing import SubamazTestCase

GARAGE_ROLES = [
	"Garage Reception",
	"Garage Technician",
	"Garage Inspector",
	"Garage Supervisor",
	"Garage Service Advisor",
	"Garage Manager",
	"Garage Accountant",
]


class TestFoundation(SubamazTestCase):
	def test_garage_roles_exist(self):
		for role in GARAGE_ROLES:
			self.assertTrue(frappe.db.exists("Role", role), f"Role {role} missing")

	def test_garage_workspace_exists(self):
		self.assertTrue(frappe.db.exists("Workspace", "Garage"))
