import frappe

# Legacy garage flow replaced by the Project-based job card.
#
# This patch is intentionally NON-DESTRUCTIVE (H1): it never deletes legacy
# garage transactions or their DocTypes. It only cleans obsolete metadata
# (reports, cards, workflow, print formats, navigation links) after proving that
# no legacy rows exist. Historical records are immutable; removing them is a
# separate, audited migration task.

REMOVED_DOCTYPES = [
	# child tables first
	"Time Log Entry",
	"Technician Assignment",
	"Additional Part Request",
	"Consumed Part Entry",
	"Delivery Checklist Item",
	"Inspection Checklist Item",
	"Personal Belonging Item",
	"Quality Checklist Item",
	"Reception Requested Service",
	"Service Checklist Template Item",
	"Service Timeline Entry",
	"Vehicle Accessory Item",
	"Vehicle Damage Marker",
	# transactions and masters
	"Repair Task",
	"Garage Job Card",
	"Service Order",
	"Vehicle Delivery",
	"Vehicle Inspection",
	"Vehicle Reception",
	"Appointment Request",
	"Service Checklist Template",
	"Garage Department",
]

REMOVED_REPORTS = [
	"Jobs Completed",
	"Job Turnaround Time",
	"Technician Productivity",
	"Parts Usage",
	"Repairs by Type",
]

REMOVED_NUMBER_CARDS = ["Active Job Cards", "Jobs Completed This Month"]

REMOVED_PRINT_FORMATS = {
	"Delivery Note": "Vehicle Delivery",
	"Vehicle Inspection Report": "Vehicle Inspection",
}

# Sidebar/Workspace link targets removed by this patch (Task/Timesheet dropped:
# the Project flow has no Tasks in version 1).
REMOVED_LINK_TARGETS = set(REMOVED_DOCTYPES) | set(REMOVED_REPORTS) | {"Task", "Timesheet"}


def execute():
	counts = _legacy_row_counts()
	_record_legacy_rows(counts)
	if sum(counts.values()):
		# Legacy transactions still exist. Preserve both the records and the
		# metadata/navigation that describes them; never delete history here.
		return

	_delete_workflow()
	_delete_reports()
	_delete_number_cards()
	_delete_print_formats()
	_delete_custom_fields()
	_delete_workspaces()

	_prune_sidebar("Garage")
	_prune_workspace("Garage")
	_prune_dashboard("Garage")

	frappe.clear_cache()


def _legacy_row_counts():
	"""Row counts for every legacy garage DocType still present on the site."""
	return {
		doctype: frappe.db.count(doctype)
		for doctype in REMOVED_DOCTYPES
		if frappe.db.exists("DocType", doctype)
	}


def _record_legacy_rows(counts):
	total = sum(counts.values())
	logger = frappe.logger("subamaz.migration")
	if total:
		logger.warning("Legacy garage docs preserved (not deleted): %s", counts)
	else:
		logger.info("No legacy garage rows found; running metadata-only cleanup.")
	return total


def _delete_doc(doctype, name):
	if frappe.db.exists(doctype, name):
		frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True, force=True)


def _delete_workflow():
	_delete_doc("Workflow", "Service Order Workflow")


def _delete_reports():
	for name in REMOVED_REPORTS:
		_delete_doc("Report", name)


def _delete_number_cards():
	for name in REMOVED_NUMBER_CARDS:
		_delete_doc("Number Card", name)


def _delete_print_formats():
	for name, doctype in REMOVED_PRINT_FORMATS.items():
		if frappe.db.get_value("Print Format", name, "doc_type") == doctype:
			_delete_doc("Print Format", name)


def _delete_custom_fields():
	_delete_doc("Custom Field", "Stock Entry-garage_job_card")


def _delete_workspaces():
	_delete_doc("Workspace", "Garage Overview")


def _prune_sidebar(name):
	if not frappe.db.exists("Sidebar", name):
		return
	doc = frappe.get_doc("Sidebar", name)
	rows = [row for row in doc.items if _link_kept(row)]
	rows = _drop_empty_breaks(rows)
	if len(rows) == len(doc.items):
		return
	doc.set("items", rows)
	doc.flags.ignore_links = True
	doc.flags.ignore_permissions = True
	doc.save()


def _prune_workspace(name):
	if not frappe.db.exists("Workspace", name):
		return
	doc = frappe.get_doc("Workspace", name)
	links = _drop_empty_breaks([row for row in doc.links if _link_kept(row)])
	cards = [row for row in doc.number_cards if row.number_card_name not in REMOVED_NUMBER_CARDS]
	content = _prune_workspace_content(doc.content)
	doc.set("links", links)
	doc.set("number_cards", cards)
	doc.content = content
	doc.flags.ignore_links = True
	doc.flags.ignore_permissions = True
	doc.save()


def _prune_dashboard(name):
	if not frappe.db.exists("Dashboard", name):
		return
	doc = frappe.get_doc("Dashboard", name)
	cards = [row for row in doc.cards if row.card not in REMOVED_NUMBER_CARDS]
	if len(cards) == len(doc.cards):
		return
	doc.set("cards", cards)
	doc.flags.ignore_permissions = True
	doc.save()


def _link_kept(row):
	if row.get("type") != "Link":
		return True
	return row.get("link_to") not in REMOVED_LINK_TARGETS


def _drop_empty_breaks(rows):
	"""Drop Section/Card breaks that no longer precede any Link."""
	kept = []
	for index, row in enumerate(rows):
		if row.get("type") in ("Section Break", "Card Break") and not _has_link_before_next_break(
			rows, index
		):
			continue
		kept.append(row)
	for idx, row in enumerate(kept, start=1):
		row.idx = idx
	return kept


def _has_link_before_next_break(rows, start):
	for row in rows[start + 1 :]:
		if row.get("type") in ("Section Break", "Card Break"):
			return False
		if row.get("type") == "Link":
			return True
	return False


def _prune_workspace_content(content):
	blocks = frappe.parse_json(content) if content else []
	if not isinstance(blocks, list):
		return content
	removed = set(REMOVED_NUMBER_CARDS)
	kept = []
	for block in blocks:
		data = block.get("data") or {}
		if block.get("type") == "number_card" and data.get("number_card_name") in removed:
			continue
		kept.append(block)
	return frappe.as_json(kept)
