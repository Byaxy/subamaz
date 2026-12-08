import frappe


def execute():
	for workspace in ("Garage",):
		if not frappe.db.exists("Workspace", workspace):
			continue
		doc = frappe.get_doc("Workspace", workspace)
		links = [link for link in doc.links if link.link_to != "Capability"]
		if len(links) != len(doc.links):
			doc.links = links
			doc.flags.ignore_permissions = True
			doc.save()

	if frappe.db.exists("Sidebar", "Garage"):
		doc = frappe.get_doc("Sidebar", "Garage")
		items = [item for item in doc.items if item.get("link_to") != "Capability"]
		if len(items) != len(doc.items):
			doc.items = items
			doc.flags.ignore_permissions = True
			doc.flags.ignore_links = True
			doc.save()

	frappe.clear_cache()
