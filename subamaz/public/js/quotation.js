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
		subamaz.garage.add_linked_actions(frm);
		if (frm.doc.project) add_quotation_actions(frm);
	},

	quotation_to(frm) {
		clear_vehicle_if_mismatch(frm);
	},

	party_name(frm) {
		clear_vehicle_if_mismatch(frm);
	},
});

function add_quotation_actions(frm) {
	if (frm.doc.docstatus === 0) {
		frm.add_custom_button(
			__("Submit Quotation"),
			() =>
				frappe.call({
					method: "subamaz.api.garage.send_quotation",
					args: { quotation: frm.doc.name },
					freeze: true,
					callback: () => frm.reload_doc(),
				}),
			__("Garage")
		);
	}
	if (frm.doc.docstatus === 1 && !["Ordered", "Lost"].includes(frm.doc.status)) {
		frm.add_custom_button(__("Record Approval"), () => approval_dialog(frm), __("Garage"));
		frm.add_custom_button(__("Record Decline"), () => decline_dialog(frm), __("Garage"));
	}
}

function approval_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Record Customer Approval"),
		fields: [
			{
				fieldname: "method",
				fieldtype: "Select",
				label: __("Approval Method"),
				options: ["In Person", "Phone", "WhatsApp", "Email", "SMS"],
				reqd: 1,
			},
			{ fieldname: "approved_by_name", fieldtype: "Data", label: __("Approved By"), reqd: 1 },
			{ fieldname: "approved_on", fieldtype: "Datetime", label: __("Approved On"), default: frappe.datetime.now_datetime() },
			{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
		],
		primary_action_label: __("Approve"),
		primary_action(values) {
			frappe.call({
				method: "subamaz.api.garage.approve",
				args: { quotation: frm.doc.name, ...values },
				freeze: true,
				callback: () => {
					dialog.hide();
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

function decline_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "lost_reason",
				fieldtype: "Select",
				label: __("Lost Reason"),
				options: ["Price", "Delay", "Went Elsewhere", "Not Needed", "Other"],
				reqd: 1,
			},
		],
		(values) =>
			frappe.call({
				method: "subamaz.api.garage.decline",
				args: {
					quotation: frm.doc.name,
					lost_reasons: [values.lost_reason],
				},
				freeze: true,
				callback: () => frm.reload_doc(),
			}),
		__("Record Decline"),
		__("Decline")
	);
}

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
