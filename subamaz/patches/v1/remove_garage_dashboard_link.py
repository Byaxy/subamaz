import frappe


def execute():
	"""Drop the broken Dashboard link from the Garage sidebar.

	The Garage Dashboard doc is not installed on this site, so the sidebar item
	404s. The job board replaces it in a later phase.
	"""
	if not frappe.db.exists("Sidebar", "Garage"):
		return

	doc = frappe.get_doc("Sidebar", "Garage")
	items = [
		row
		for row in doc.items
		if not (row.get("link_type") == "Dashboard" and row.get("link_to") == "Garage")
	]
	if len(items) == len(doc.items):
		return

	doc.set("items", items)
	doc.flags.ignore_links = True
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.clear_cache()
