// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Task", {
	refresh(frm) {
		if (!frm.doc.garage_task) return;
		if (frm.doc.project) {
			frm.add_custom_button(
				__("Open Garage Job"),
				() => frappe.set_route("Form", "Project", frm.doc.project),
				__("Garage")
			);
		}
		if (!["Completed", "Cancelled"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Log Time"),
				() =>
					frappe.prompt(
						[
							{ fieldname: "hours", fieldtype: "Float", label: __("Hours"), reqd: 1 },
							{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
						],
						(values) =>
							frappe.call({
								method: "subamaz.api.garage.log_time",
								args: {
									project: frm.doc.project,
									task: frm.doc.name,
									hours: values.hours,
									notes: values.notes,
								},
								freeze: true,
								callback: (r) => {
									if (r.message && r.message.timesheet)
										frappe.set_route("Form", "Timesheet", r.message.timesheet);
								},
							}),
						__("Log Time"),
						__("Create Draft")
					),
				__("Garage")
			);
		}
	},
});
