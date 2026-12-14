// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Garage Settings", {
	refresh(frm) {
		frm.add_custom_button(
			__("Run Service Reminders"),
			() =>
				frappe.call({
					method: "subamaz.api.garage.run_reminders",
					freeze: true,
					callback: () =>
						frappe.show_alert({
							message: __("Service reminders evaluated"),
							indicator: "green",
						}),
				}),
			__("Garage")
		);
	},
});
