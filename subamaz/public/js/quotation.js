// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Quotation", {
	setup(frm) {
		// Only vehicles belonging to the selected customer are selectable.
		frm.set_query("garage_vehicle", () => {
			if (frm.doc.quotation_to !== "Customer" || !frm.doc.party_name) return {};
			return { filters: { customer: frm.doc.party_name } };
		});
	},

	refresh(frm) {
		subamaz.vehicle_action.add_button(frm);
	},

	quotation_to(frm) {
		clear_vehicle_if_mismatch(frm);
	},

	party_name(frm) {
		// Clear a vehicle that belongs to a different customer.
		clear_vehicle_if_mismatch(frm);
	},
});

function clear_vehicle_if_mismatch(frm) {
	if (!frm.doc.garage_vehicle) return;
	if (frm.doc.quotation_to !== "Customer" || !frm.doc.party_name) {
		frm.set_value("garage_vehicle", null);
		return;
	}
	frappe.db
		.get_value("Garage Vehicle", frm.doc.garage_vehicle, "customer")
		.then((r) => {
			if (r.message && r.message.customer !== frm.doc.party_name)
				frm.set_value("garage_vehicle", null);
		});
}
