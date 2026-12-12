// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

window.subamaz = window.subamaz || {};

subamaz.garage = {
	manifest(project) {
		return frappe
			.call({
				method: "subamaz.api.garage.get_job_actions",
				args: { project },
			})
			.then((r) => r.message || []);
	},

	call(method, args) {
		return frappe.call({
			method: `subamaz.api.garage.${method}`,
			args,
			freeze: true,
		});
	},

	require_saved(frm, fn) {
		if (!frm.is_dirty()) {
			fn();
			return;
		}
		frappe.show_alert({
			message: __("Save changes before continuing."),
			indicator: "orange",
		});
		frm.scroll_to_field?.("work_items");
	},

	open_job(frm) {
		if (!frm.doc.project) return;
		frappe.set_route("Form", "Project", frm.doc.project);
	},

	add_open_job(frm) {
		if (frm.doc.doctype === "Project" || !frm.doc.project) return;
		if (frm.meta.has_field("project") === false) return;
		frm.add_custom_button(
			__("Open Garage Job"),
			() => this.open_job(frm),
			__("Garage")
		);
	},

	add_linked_actions(frm) {
		if (!frm.doc.project) return;
		this.add_open_job(frm);
		if (frm.doc.doctype === "Quotation") return;
		frm.add_custom_button(
			__("Garage Job"),
			() => this.open_job(frm),
			__("View")
		);
	},
};
