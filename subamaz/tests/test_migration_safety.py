# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

import inspect
from unittest import mock

import frappe

from subamaz.patches.v1 import (
	remove_capability_system,
	remove_legacy_garage_doctypes,
	remove_petty_cash_log,
)
from subamaz.testing import SubamazTestCase

METADATA_DOCTYPES = {
	"Workflow",
	"Report",
	"Number Card",
	"Print Format",
	"Custom Field",
	"Workspace",
}


class TestMigrationSafety(SubamazTestCase):
	def test_record_and_doctype_deletion_helpers_absent(self):
		for name in ("_purge_records", "_delete_doctypes"):
			self.assertFalse(
				hasattr(remove_legacy_garage_doctypes, name),
				f"{name} must not exist; migration must preserve history",
			)

	def test_legacy_patch_source_has_no_record_deletion(self):
		source = inspect.getsource(remove_legacy_garage_doctypes)
		self.assertNotIn("frappe.db.delete", source)
		self.assertNotIn('frappe.delete_doc("DocType"', source)

	def test_legacy_cleanup_skipped_when_rows_exist(self):
		with (
			mock.patch.object(
				remove_legacy_garage_doctypes,
				"_legacy_row_counts",
				return_value={"Service Order": 3},
			),
			mock.patch.object(
				remove_legacy_garage_doctypes, "_delete_workflow"
			) as delete_workflow,
			mock.patch.object(
				remove_legacy_garage_doctypes, "_prune_sidebar"
			) as prune_sidebar,
			mock.patch.object(
				remove_legacy_garage_doctypes, "_prune_workspace"
			) as prune_workspace,
		):
			remove_legacy_garage_doctypes.execute()

		delete_workflow.assert_not_called()
		prune_sidebar.assert_not_called()
		prune_workspace.assert_not_called()

	def test_legacy_cleanup_runs_when_no_rows(self):
		with (
			mock.patch.object(
				remove_legacy_garage_doctypes, "_legacy_row_counts", return_value={}
			),
			mock.patch.object(
				remove_legacy_garage_doctypes, "_delete_workflow"
			) as delete_workflow,
		):
			remove_legacy_garage_doctypes.execute()

		delete_workflow.assert_called_once()

	def test_legacy_cleanup_is_idempotent(self):
		remove_legacy_garage_doctypes.execute()
		remove_legacy_garage_doctypes.execute()

	def test_missing_legacy_doctype_does_not_fail(self):
		self.assertFalse(frappe.db.exists("DocType", "Service Order"))
		remove_legacy_garage_doctypes.execute()

	def test_petty_cash_patch_does_not_delete(self):
		source = inspect.getsource(remove_petty_cash_log)
		self.assertNotIn("frappe.db.delete", source)
		self.assertNotIn("frappe.delete_doc", source)

	def test_capability_patch_does_not_delete(self):
		source = inspect.getsource(remove_capability_system)
		self.assertNotIn("frappe.db.delete", source)
		self.assertNotIn("frappe.delete_doc", source)
