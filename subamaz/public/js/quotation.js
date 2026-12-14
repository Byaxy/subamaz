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
	if (frm.doc.docstatus === 1) {
		frm.add_custom_button(__("Line Decisions"), () => line_decisions_dialog(frm), __("Garage"));
		frm.add_custom_button(
			__("Print Estimate"),
			() => frappe.utils.print("Quotation", frm.doc.name, "Garage Estimate"),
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


function line_decisions_dialog(frm) {
	const rows = (frm.doc.items || []).map((item) => ({
		name: item.name,
		item_code: item.item_code,
		qty: item.qty,
		status: item.garage_approval_status || "Pending",
		approved_qty: item.garage_approved_qty || item.qty,
		deferred_until: item.garage_deferred_until || null,
		reason: "",
	}));
	const dialog = new frappe.ui.Dialog({
		title: __("Line Decisions"),
		size: "large",
		fields: [
			{
				fieldname: "rows",
				fieldtype: "Table",
				label: __("Quotation Lines"),
				in_place_edit: true,
				fields: [
					{ fieldname: "item_code", fieldtype: "Data", label: __("Item"), in_list_view: 1, read_only: 1 },
					{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), in_list_view: 1, read_only: 1 },
					{
						fieldname: "status",
						fieldtype: "Select",
						label: __("Decision"),
						options: ["Pending", "Approved", "Declined", "Deferred"],
						in_list_view: 1,
					},
					{ fieldname: "approved_qty", fieldtype: "Float", label: __("Approved Qty"), in_list_view: 1 },
					{ fieldname: "deferred_until", fieldtype: "Date", label: __("Deferred Until"), in_list_view: 1 },
					{ fieldname: "reason", fieldtype: "Data", label: __("Reason"), in_list_view: 1 },
				],
				data: rows,
			},
		],
		primary_action_label: __("Save Decisions"),
		primary_action(values) {
			const decisions = (values.rows || [])
				.filter((row) => row.status && row.status !== "Pending")
				.map((row) => ({
					name: row.name,
					status: row.status,
					qty: row.approved_qty,
					deferred_until: row.deferred_until,
					reason: row.reason,
				}));
			if (!decisions.length) {
				frappe.msgprint(__("Record at least one line decision."));
				return;
			}
			frappe.call({
				method: "subamaz.api.garage.record_line_decisions",
				args: { quotation: frm.doc.name, decisions },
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
