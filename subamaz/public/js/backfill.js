// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

const BACKFILL_DOCTYPES = [
	"Quotation",
	"Sales Order",
	"Sales Invoice",
	"Delivery Note",
	"Payment Entry",
	"Purchase Invoice",
	"Purchase Order",
	"Stock Entry",
];

BACKFILL_DOCTYPES.forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.doc.docstatus !== 1 || frm.doc.project) return;
			frm.add_custom_button(
				__("Assign to Garage Job"),
				() => assign_dialog(frm),
				__("Actions")
			);
		},
	});
});

function assign_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Assign to Garage Job"),
		fields: [
			{
				fieldname: "project",
				fieldtype: "Link",
				options: "Project",
				label: __("Existing Job"),
			},
			{
				fieldname: "still_in_garage",
				fieldtype: "Check",
				label: __("Car is still in the garage"),
				depends_on: "eval:!doc.project",
			},
			{
				fieldname: "stage",
				fieldtype: "Select",
				label: __("Stage"),
				options: ["Approved", "In Repair", "Quality Check", "Ready"],
				default: "Approved",
				depends_on: "eval:!doc.project && doc.still_in_garage",
			},
		],
		primary_action_label: __("Assign"),
		primary_action(values) {
			frappe.call({
				method: "subamaz.api.backfill.assign_documents",
				args: {
					doctype: frm.doc.doctype,
					name: frm.doc.name,
					project: values.project || null,
					still_in_garage: values.still_in_garage ? 1 : 0,
					stage: values.stage,
				},
				freeze: true,
				callback: (r) => {
					if (r.exc) return;
					dialog.hide();
					frm.reload_doc();
					frappe.show_alert({ message: __("Linked to {0}", [r.message.project]), indicator: "green" });
				},
			});
		},
	});
	dialog.show();
}

window.subamaz = window.subamaz || {};
subamaz.backfill = {
	sync_history(frm) {
		frappe.call({
			method: "subamaz.api.backfill.sync_vehicle_history",
			args: { garage_vehicle: frm.doc.name },
			freeze: true,
			callback: (r) => {
				const preview = r.message;
				if (!preview || !preview.groups.length) {
					frappe.msgprint(__("No unlinked documents were found for this vehicle."));
					return;
				}
				const rows = preview.groups
					.slice(0, 25)
					.map((group) => `<li>${frappe.utils.escape_html(group.source_name)} — ${group.documents.length} documents</li>`)
					.join("");
				const html = `<p>${__("Groups")}: <b>${preview.totals.groups}</b> · ${__("Documents")}: <b>${preview.totals.documents}</b></p><ul>${rows}</ul>`;
				const dialog = new frappe.ui.Dialog({
					title: __("Sync History"),
					size: "large",
					fields: [{ fieldname: "summary", fieldtype: "HTML", options: html }],
					primary_action_label: __("Create Jobs"),
					primary_action() {
						frappe.call({
							method: "subamaz.api.backfill.commit",
							args: { proposal: preview },
							freeze: true,
							callback: (res) => {
								if (res.exc) return;
								dialog.hide();
								frm.reload_doc();
								frappe.show_alert({
									message: __("Created {0} job(s)", [res.message.created]),
									indicator: "green",
								});
							},
						});
					},
				});
				dialog.show();
			},
		});
	},
};
