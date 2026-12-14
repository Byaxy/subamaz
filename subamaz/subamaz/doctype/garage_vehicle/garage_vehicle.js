// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Garage Vehicle", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(
			__("Sync History"),
			() => subamaz.backfill.sync_history(frm),
			__("Garage")
		);
		if (frm.doc.active_project) {
			frm.add_custom_button(__("Open Active Job"), () =>
				frappe.set_route("Form", "Project", frm.doc.active_project)
			);
			return;
		}
		frm.add_custom_button(__("Check In"), () => check_in_dialog(frm), __("Garage"));
	},

	setup(frm) {
		// Only models belonging to the selected make are selectable.
		frm.set_query("model", () => {
			if (!frm.doc.make) return {};
			return { filters: { make: frm.doc.make } };
		});
	},

	make(frm) {
		// Clear a model that belongs to a different make.
		if (!frm.doc.model) return;
		if (!frm.doc.make) {
			frm.set_value("model", null);
			return;
		}
		frappe.db.get_value("Vehicle Model", frm.doc.model, "make").then((r) => {
			if (r.message && r.message.make !== frm.doc.make) frm.set_value("model", null);
		});
	},
});

function check_in_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Check In Vehicle"),
		fields: [
			{ fieldname: "odometer_in", fieldtype: "Int", label: __("Odometer In (km)"), default: frm.doc.current_mileage },
			{
				fieldname: "fuel_level",
				fieldtype: "Select",
				label: __("Fuel Level"),
				options: ["Empty", "1/4", "1/2", "3/4", "Full"],
			},
			{ fieldname: "customer_complaint", fieldtype: "Small Text", label: __("Customer Instructions") },
			{ fieldname: "promise_date", fieldtype: "Date", label: __("Promise Date") },
			{ fieldname: "brought_by", fieldtype: "Data", label: __("Brought By") },
			{ fieldname: "brought_by_phone", fieldtype: "Data", label: __("Brought By Phone") },
			{ fieldname: "items_left_in_car", fieldtype: "Small Text", label: __("Items Left In Car") },
			{
				fieldname: "visit_type",
				fieldtype: "Select",
				label: __("Visit Type"),
				options: ["New Repair", "Rework", "Warranty"],
				default: "New Repair",
			},
			{
				fieldname: "warranty_override_reason",
				fieldtype: "Small Text",
				label: __("Out-of-warranty Override Reason"),
				depends_on: "eval:doc.visit_type=='Warranty'",
				description: __("Only a Garage Manager can override an expired warranty."),
			},
			{
				fieldname: "rework_of",
				fieldtype: "Link",
				options: "Project",
				label: __("Rework Of"),
				depends_on: "eval:doc.visit_type!='New Repair'",
				get_query: () => ({
					filters: { garage_vehicle: frm.doc.name, status: "Completed" },
				}),
			},
		],
		primary_action_label: __("Check In"),
		primary_action(values) {
			frappe.call({
				method: "subamaz.api.garage.check_in",
				args: { garage_vehicle: frm.doc.name, ...values },
				freeze: true,
				callback: (r) => {
					if (r.exc) return;
					dialog.hide();
					if (r.message && r.message.project) {
						frappe.set_route("Form", "Project", r.message.project);
					}
				},
			});
		},
	});
	dialog.show();
}
