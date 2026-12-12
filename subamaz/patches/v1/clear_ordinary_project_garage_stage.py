import frappe


def execute():
	"""H2: remove the old global `Received` default from ordinary Projects.

	Before H2 every Project inherited `garage_stage = Received`. Garage jobs are
	now identified by a Garage Vehicle or the configured Vehicle Repair project
	type, so clear the stray value on unrelated Projects. Garage jobs keep it.
	"""
	project_type = (
		frappe.db.get_single_value("Garage Settings", "project_type") or "Vehicle Repair"
	)
	frappe.db.sql(
		"""
		UPDATE `tabProject`
		SET garage_stage = NULL
		WHERE (garage_vehicle IS NULL OR garage_vehicle = '')
		  AND (project_type IS NULL OR project_type = '' OR project_type <> %(project_type)s)
		  AND garage_stage = 'Received'
		""",
		{"project_type": project_type},
	)
	frappe.clear_cache(doctype="Project")
