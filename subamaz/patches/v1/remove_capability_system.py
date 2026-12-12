import frappe

GATED_DOCTYPES = ("Role Capability", "Capability")


def execute():
	"""H1: preserve legacy capability records and DocTypes.

	The capability system is superseded, but its rows are never purged by app
	migration. Record remaining row counts and leave everything in place.
	"""
	logger = frappe.logger("subamaz.migration")
	for doctype in GATED_DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		logger.info(
			"%s preserved (not deleted): %s row(s)", doctype, frappe.db.count(doctype)
		)
