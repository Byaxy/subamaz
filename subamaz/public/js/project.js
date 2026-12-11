// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.garage_vehicle) return;
		const stage = frm.doc.garage_stage;

		if (stage === "Received") {
			add_button(frm, __("Start Check-up"), () =>
				call(frm, "start_checkup", { project: frm.doc.name })
			);
		}

		if (["Received", "Check-up"].includes(stage)) {
			add_button(frm, __("Make Quotation"), () => quotation_dialog(frm, "Repair"));
		}

		if (["Approved", "In Repair", "Quality Check", "Ready"].includes(stage)) {
			add_button(frm, __("Extra Quotation"), () => quotation_dialog(frm, "Extra Work"));
		}

		if (stage === "Quoted") {
			add_button(frm, __("Send Quotation"), () => send_dialog(frm));
			add_button(frm, __("Customer Approved"), () => approve_dialog(frm));
			add_button(frm, __("Customer Declined"), () => decline_dialog(frm));
		}

		if (stage === "Declined") {
			add_button(frm, __("Check-up Fee Invoice"), () => fee_dialog(frm));
		}

		if (["Approved", "In Repair", "Quality Check", "Ready"].includes(stage)) {
			add_button(frm, __("Receive Deposit"), () => deposit_dialog(frm));
		}

		if (["Received", "Check-up", "Quoted"].includes(stage)) {
			add_button(frm, __("Cancel Check-in"), () => cancel_checkin(frm));
		}

		if (["Approved", "In Repair"].includes(stage)) {
			add_button(frm, __("Start Work"), () => start_work_dialog(frm));
		}

		if (stage === "In Repair") {
			add_button(frm, __("Work Done"), () => work_done(frm));
		}

		if (stage === "Quality Check") {
			add_button(frm, __("QC Pass"), () => qc_pass(frm));
			add_button(frm, __("QC Fail"), () => qc_fail(frm));
		}

		if (["Approved", "In Repair", "Quality Check", "Ready"].includes(stage)) {
			add_button(frm, __("Buy Part"), () => buy_part_dialog(frm));
		}

		if (["Approved", "In Repair"].includes(stage)) {
			add_button(frm, __("Stop Job"), () => stop_job(frm));
		}

		if (stage === "Ready") {
			add_button(frm, __("Make Invoice"), () => make_invoice(frm));
			add_button(frm, __("Receive Payment"), () => receive_payment_dialog(frm));
			add_button(frm, __("Make Receipt"), () => receipt_dialog(frm));
			add_button(frm, __("Release on Credit"), () => release_credit(frm));
			add_button(frm, __("Hand Over"), () => handover_dialog(frm));
		}

		if (stage === "Declined") {
			add_button(frm, __("Waive Fee"), () => waive_fee(frm));
			add_button(frm, __("Hand Over"), () => handover_dialog(frm));
		}

		if (frm.doc.job_closed) {
			add_button(frm, __("Reopen Job"), () => reopen_job(frm));
		}
	},
});

function add_button(frm, label, action) {
	frm.add_custom_button(label, action, __("Garage"));
}

function call(frm, method, args, on_success) {
	frappe.call({
		method: `subamaz.api.garage.${method}`,
		args,
		freeze: true,
		callback: (r) => {
			if (r.exc) return;
			frm.reload_doc();
			if (on_success) on_success(r.message || {});
		},
	});
}

function quotation_dialog(frm, billing_type) {
	const dialog = new frappe.ui.Dialog({
		title: __("Make Quotation"),
		size: "large",
		fields: [
			{
				fieldname: "billing_type",
				fieldtype: "Select",
				label: __("Billing Type"),
				options: ["Repair", "Extra Work"],
				default: billing_type,
				reqd: 1,
			},
			{
				fieldname: "items",
				fieldtype: "Table",
				label: __("Items"),
				in_place_edit: true,
				fields: [
					{
						fieldname: "item_code",
						fieldtype: "Link",
						options: "Item",
						label: __("Item"),
						in_list_view: 1,
						reqd: 1,
						onchange: function () {
							const grid_row = this.grid_row || this.layout?.grid_row;
							const row = grid_row && grid_row.doc;
							if (!row || !row.item_code) return;
							const item_code = row.item_code;
							frappe.call({
								method: "subamaz.api.garage.get_item_rate",
								args: { item_code, project: frm.doc.name, qty: row.qty || 1 },
								callback: (r) => {
									if (!r.message || row.item_code !== item_code) return;
									row.rate = r.message.rate || 0;
									if (!row.description) {
										row.description = r.message.description || "";
									}
									grid_row.refresh_field("rate");
									grid_row.refresh_field("description");
								},
							});
						},
					},
					{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), default: 1, in_list_view: 1 },
					{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), in_list_view: 1 },
					{ fieldname: "description", fieldtype: "Small Text", label: __("Description"), in_list_view: 1 },
				],
			},
		],
		primary_action_label: __("Create Quotation"),
		primary_action(values) {
			if (!values.items || !values.items.length) {
				frappe.msgprint(__("Add at least one item."));
				return;
			}
			call(
				frm,
				"make_quotation",
				{ project: frm.doc.name, items: values.items, billing_type: values.billing_type },
				(message) => {
					dialog.hide();
					if (message.quotation) {
						frappe.set_route("Form", "Quotation", message.quotation);
					}
				}
			);
		},
	});
	dialog.show();
}

function send_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "quotation",
				fieldtype: "Link",
				options: "Quotation",
				label: __("Quotation"),
				reqd: 1,
				get_query: () => ({
					filters: { project: frm.doc.name, docstatus: ["in", [0, 1]] },
				}),
			},
		],
		(values) => call(frm, "send_quotation", { quotation: values.quotation }),
		__("Send Quotation"),
		__("Send")
	);
}

function approve_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Record Customer Approval"),
		fields: [
			quotation_field(frm),
			{
				fieldname: "method",
				fieldtype: "Select",
				label: __("Approval Method"),
				options: ["In Person", "Phone", "WhatsApp", "Email", "SMS"],
				reqd: 1,
			},
			{ fieldname: "approved_by_name", fieldtype: "Data", label: __("Approved By"), reqd: 1 },
			{ fieldname: "approved_on", fieldtype: "Datetime", label: __("Approved On"), default: frappe.datetime.now_datetime() },
			{ fieldname: "consent_attachment", fieldtype: "Attach", label: __("Consent Attachment") },
			{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
		],
		primary_action_label: __("Approve"),
		primary_action(values) {
			call(frm, "approve", values, () => dialog.hide());
		},
	});
	dialog.show();
}

function decline_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Record Customer Decline"),
		fields: [
			quotation_field(frm),
			{
				fieldname: "lost_reason",
				fieldtype: "Select",
				label: __("Lost Reason"),
				options: ["Price", "Delay", "Went Elsewhere", "Not Needed", "Other"],
				reqd: 1,
			},
			{ fieldname: "detailed_reason", fieldtype: "Small Text", label: __("Details") },
		],
		primary_action_label: __("Decline"),
		primary_action(values) {
			call(
				frm,
				"decline",
				{
					quotation: values.quotation,
					lost_reasons: [values.lost_reason],
					detailed_reason: values.detailed_reason,
				},
				() => dialog.hide()
			);
		},
	});
	dialog.show();
}

function fee_dialog(frm) {
	frappe.prompt(
		[{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), reqd: 1 }],
		(values) => call(frm, "checkup_fee_invoice", { project: frm.doc.name, rate: values.rate }),
		__("Check-up Fee Invoice"),
		__("Create Draft")
	);
}

function deposit_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Receive Deposit"),
		fields: [
			{
				fieldname: "sales_order",
				fieldtype: "Link",
				options: "Sales Order",
				label: __("Sales Order"),
				reqd: 1,
				get_query: () => ({
					filters: { project: frm.doc.name, docstatus: 1 },
				}),
			},
			{ fieldname: "amount", fieldtype: "Currency", label: __("Amount"), reqd: 1 },
			{
				fieldname: "mode_of_payment",
				fieldtype: "Link",
				options: "Mode of Payment",
				label: __("Mode of Payment"),
				reqd: 1,
			},
			{ fieldname: "reference_no", fieldtype: "Data", label: __("Reference No") },
		],
		primary_action_label: __("Receive"),
		primary_action(values) {
			call(frm, "receive_deposit", values, (message) => {
				dialog.hide();
				if (message.receipt) frappe.set_route("Form", "Receipt", message.receipt);
			});
		},
	});
	dialog.show();
}

function quotation_field(frm) {
	return {
		fieldname: "quotation",
		fieldtype: "Link",
		options: "Quotation",
		label: __("Quotation"),
		reqd: 1,
		get_query: () => ({
			filters: { project: frm.doc.name, docstatus: 1 },
		}),
	};
}

function cancel_checkin(frm) {
	frappe.confirm(__("Cancel this check-in? This cannot be undone."), () =>
		call(frm, "cancel_checkin", { project: frm.doc.name })
	);
}

function start_work_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Start Work"),
		fields: [
			{
				fieldname: "technician",
				fieldtype: "Link",
				options: "Employee",
				label: __("Technician"),
				default: frm.doc.technician,
			},
		],
		primary_action_label: __("Start Work"),
		primary_action(values) {
			call(frm, "start_work", { project: frm.doc.name, ...values }, () =>
				dialog.hide()
			);
		},
	});
	dialog.show();
}

function work_done(frm) {
	frappe.confirm(__("Mark all work as done and send the job to quality check?"), () =>
		call(frm, "work_done", { project: frm.doc.name })
	);
}

function qc_pass(frm) {
	frappe.confirm(__("Pass the quality check?"), () =>
		call(frm, "qc_pass", { project: frm.doc.name })
	);
}

function qc_fail(frm) {
	frappe.prompt(
		[{ fieldname: "qc_notes", fieldtype: "Small Text", label: __("Failure Note"), reqd: 1 }],
		(values) => call(frm, "qc_fail", { project: frm.doc.name, qc_notes: values.qc_notes }),
		__("QC Fail"),
		__("Fail")
	);
}

function buy_part_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Buy Part"),
		fields: [
			{
				fieldname: "supplier",
				fieldtype: "Link",
				options: "Supplier",
				label: __("Supplier"),
				reqd: 1,
			},
			{
				fieldname: "item_code",
				fieldtype: "Link",
				options: "Item",
				label: __("Item"),
				reqd: 1,
			},
			{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), default: 1, reqd: 1 },
			{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), reqd: 1 },
			{ fieldname: "update_stock", fieldtype: "Check", label: __("Update Stock") },
			{ fieldname: "is_paid", fieldtype: "Check", label: __("Is Paid") },
			{
				fieldname: "warehouse",
				fieldtype: "Link",
				options: "Warehouse",
				label: __("Warehouse"),
				depends_on: "eval:doc.update_stock",
			},
			{
				fieldname: "mode_of_payment",
				fieldtype: "Link",
				options: "Mode of Payment",
				label: __("Mode of Payment"),
				depends_on: "eval:doc.is_paid",
			},
		],
		primary_action_label: __("Create Purchase Invoice"),
		primary_action(values) {
			call(frm, "buy_part", { project: frm.doc.name, ...values }, (message) => {
				dialog.hide();
				if (message.purchase_invoice) {
					frappe.set_route("Form", "Purchase Invoice", message.purchase_invoice);
				}
			});
		},
	});
	dialog.show();
}

function stop_job(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "stop_job", { project: frm.doc.name, reason: values.reason }),
		__("Stop Job"),
		__("Stop")
	);
}

function make_invoice(frm) {
	call(frm, "make_invoice", { project: frm.doc.name }, (message) => {
		if (message.sales_invoice) frappe.set_route("Form", "Sales Invoice", message.sales_invoice);
	});
}

function receive_payment_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Receive Payment"),
		fields: [
			{
				fieldname: "sales_invoice",
				fieldtype: "Link",
				options: "Sales Invoice",
				label: __("Invoice"),
				reqd: 1,
				get_query: () => ({
					filters: { project: frm.doc.name, docstatus: 1 },
				}),
			},
			{ fieldname: "amount", fieldtype: "Currency", label: __("Amount") },
			{
				fieldname: "mode_of_payment",
				fieldtype: "Link",
				options: "Mode of Payment",
				label: __("Mode of Payment"),
				reqd: 1,
			},
			{ fieldname: "reference_no", fieldtype: "Data", label: __("Reference No") },
		],
		primary_action_label: __("Receive"),
		primary_action(values) {
			call(frm, "receive_payment", values, () => dialog.hide());
		},
	});
	dialog.show();
}

function receipt_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "payment_entry",
				fieldtype: "Link",
				options: "Payment Entry",
				label: __("Payment Entry"),
				reqd: 1,
				get_query: () => ({
					filters: {
						project: frm.doc.name,
						docstatus: 1,
						payment_type: "Receive",
						custom_receipt: ["is", "not set"],
					},
				}),
			},
		],
		(values) =>
			call(frm, "make_receipt", { payment_entry: values.payment_entry }, (message) => {
				if (message.receipt) frappe.set_route("Form", "Receipt", message.receipt);
			}),
		__("Make Receipt"),
		__("Create")
	);
}

function handover_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Hand Over Vehicle"),
		fields: [
			{ fieldname: "odometer_out", fieldtype: "Int", label: __("Odometer Out (km)"), reqd: 1 },
			{ fieldname: "delivered_to", fieldtype: "Data", label: __("Delivered To") },
			{ fieldname: "warranty_days", fieldtype: "Int", label: __("Warranty (days)"), default: 30 },
			{ fieldname: "warranty_note", fieldtype: "Small Text", label: __("Warranty Note") },
			{ fieldname: "next_service_date", fieldtype: "Date", label: __("Next Service Date") },
			{ fieldname: "next_service_km", fieldtype: "Int", label: __("Next Service (km)") },
		],
		primary_action_label: __("Hand Over"),
		primary_action(values) {
			call(frm, "hand_over", { project: frm.doc.name, ...values }, () => dialog.hide());
		},
	});
	dialog.show();
}

function waive_fee(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "waive_fee", { project: frm.doc.name, reason: values.reason }),
		__("Waive Fee"),
		__("Waive")
	);
}

function release_credit(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "release_credit", { project: frm.doc.name, reason: values.reason }),
		__("Release on Credit"),
		__("Release")
	);
}

function reopen_job(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Reopen Job"),
		fields: [
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
			{
				fieldname: "stage",
				fieldtype: "Select",
				label: __("Reopen Into"),
				options: ["In Repair", "Ready"],
				default: "In Repair",
				reqd: 1,
			},
		],
		primary_action_label: __("Reopen"),
		primary_action(values) {
			call(frm, "reopen", { project: frm.doc.name, ...values }, () => dialog.hide());
		},
	});
	dialog.show();
}
