import json
import os

import frappe

# The declarative Custom Field schema lives in fixtures/custom_field.json, which
# `bench migrate` imports. This module is a thin consumer so earlier patch steps
# (reorder) can run on fresh sites before the fixture import, and so a single
# spec owns the fields instead of duplicated Python literals.
MODULE = "Subamaz"

FIXTURE_PATH = os.path.join(
	os.path.dirname(__file__), "..", "..", "fixtures", "custom_field.json"
)


def _load_fixture():
	with open(FIXTURE_PATH) as handle:
		return json.load(handle)


def _group_by_doctype(records):
	grouped = {}
	for record in records:
		grouped.setdefault(record["dt"], []).append(record)
	return grouped


FIELDS = _group_by_doctype(_load_fixture())

_SKIP_KEYS = {
	"doctype",
	"name",
	"parent",
	"parentfield",
	"parenttype",
	"idx",
	"docstatus",
	"modified",
	"modified_by",
	"creation",
	"owner",
}


def execute():
	for record in _load_fixture():
		_ensure_custom_field(record["dt"], record)


def _ensure_custom_field(dt, spec):
	name = spec.get("name") or f"{dt}-{spec['fieldname']}"
	values = {
		key: value
		for key, value in spec.items()
		if key not in _SKIP_KEYS and key not in ("dt", "fieldname")
	}
	values["dt"] = dt
	values["fieldname"] = spec["fieldname"]
	values["module"] = MODULE

	if frappe.db.exists("Custom Field", name):
		_sync_existing(frappe.get_doc("Custom Field", name), values)
		return
	frappe.get_doc({"doctype": "Custom Field", **values}).insert(ignore_permissions=True)


def _sync_existing(existing, values):
	changed = False
	for key, value in values.items():
		if key == "dt":
			continue
		if existing.get(key) != value:
			existing.set(key, value)
			changed = True
	if changed:
		existing.save(ignore_permissions=True)
