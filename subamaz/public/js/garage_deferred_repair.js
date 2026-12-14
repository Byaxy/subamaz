// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Garage Deferred Repair", {
	refresh(frm) {
		if (frm.doc.originating_project) {
			frm.add_custom_button(
				__("Open Garage Job"),
				() => frappe.set_route("Form", "Project", frm.doc.originating_project),
				__("Garage")
			);
		}
		if (["Open", "Booked"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Convert to Quotation"),
				() => convert_dialog(frm),
				__("Garage")
			);
			frm.add_custom_button(__("Mark Lost"), () => lost_dialog(frm), __("Garage"));
		}
	},
});

function convert_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "quotation",
				fieldtype: "Link",
				options: "Quotation",
				label: __("Draft Quotation"),
				reqd: 1,
				get_query: () => ({ filters: { docstatus: 0 } }),
			},
		],
		(values) =>
			frappe.call({
				method: "subamaz.api.garage.convert_deferred",
				args: { deferred: frm.doc.name, quotation: values.quotation },
				freeze: true,
				callback: () => frm.reload_doc(),
			}),
		__("Convert to Quotation"),
		__("Convert")
	);
}

function lost_dialog(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => {
			frm.set_value("status", "Lost");
			frm.set_value(
				"notes",
				[frm.doc.notes, __("Marked lost: {0}", [values.reason])].filter(Boolean).join("\n")
			);
			frm.save();
		},
		__("Mark Lost"),
		__("Save")
	);
}
