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

	project_from_doc(frm) {
		if (frm.doc.project) return frm.doc.project;
		if (frm.doc.garage_project) return frm.doc.garage_project;
		for (const row of frm.doc.time_logs || []) {
			if (row.project) return row.project;
		}
		return null;
	},

	open_job(frm) {
		const project = this.project_from_doc(frm);
		if (!project) return;
		frappe.set_route("Form", "Project", project);
	},

	open_created(frm, doctype, name) {
		if (!frm.doc.name || !name) return;
		const project = frm.doc.name;
		frappe.route_hooks.after_submit = (form) => {
			if (form.doc.doctype === doctype && form.doc.name === name) {
				frappe.set_route("Form", "Project", project);
			}
		};
		frappe.set_route("Form", doctype, name);
	},

	add_open_job(frm) {
		if (frm.doc.doctype === "Project" || !this.project_from_doc(frm)) return;
		if (frm.meta.has_field("project") === false) return;
		frm.add_custom_button(
			__("Open Garage Job"),
			() => this.open_job(frm),
			__("Garage")
		);
	},

	add_linked_actions(frm) {
		if (!this.project_from_doc(frm)) return;
		this.add_open_job(frm);
		if (frm.doc.doctype === "Quotation") return;
		frm.add_custom_button(
			__("Garage Job"),
			() => this.open_job(frm),
			__("View")
		);
	},
};
