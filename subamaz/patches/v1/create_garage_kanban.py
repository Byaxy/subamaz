import frappe

BOARD = "Garage Jobs"


def execute():
	if frappe.db.exists("Kanban Board", BOARD):
		return
	frappe.get_doc(
		{
			"doctype": "Kanban Board",
			"kanban_board_name": BOARD,
			"reference_doctype": "Project",
			"field_name": "garage_stage",
			"filters": frappe.as_json([["Project", "project_type", "=", "Vehicle Repair"]]),
			"use_kanban_v2": 1,
			"private": 0,
			"module": "Subamaz",
		}
	).insert(ignore_permissions=True)
