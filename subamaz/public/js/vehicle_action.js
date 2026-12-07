// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

window.subamaz = window.subamaz || {};

subamaz.vehicle_action = {
	add_button(frm) {
		if (frm.doc.docstatus !== 1) return;
		if (!this.applies_to(frm)) return;
		frm.add_custom_button(
			__("Set Vehicle"),
			() => this.open(frm),
			__("Actions")
		);
	},

	applies_to(frm) {
		if (frm.doc.doctype === "Quotation")
			return frm.doc.quotation_to === "Customer" && !!frm.doc.party_name;
		return !!frm.doc.customer;
	},

	open(frm) {
		frappe
			.call({
				method: "subamaz.api.vehicle.get_vehicle_context",
				args: { doctype: frm.doc.doctype, name: frm.doc.name },
				freeze: true,
			})
			.then((r) => {
				const context = r.message;
				if (!context) return;
				if ((context.conflicts || []).length) {
					this.show_conflicts(context.conflicts);
					return;
				}
				this.show_prompt(frm, context);
			});
	},

	show_conflicts(conflicts) {
		frappe.msgprint({
			title: __("Conflicting Linked Vehicles"),
			indicator: "red",
			message: conflicts
				.map((row) => __("{0} {1}: {2}", [row.doctype, row.name, row.vehicle]))
				.join("<br>"),
		});
	},

	show_prompt(frm, context) {
		frappe.prompt(
			[
				{
					fieldname: "garage_vehicle",
					fieldtype: "Link",
					label: __("Vehicle"),
					options: "Garage Vehicle",
					reqd: 1,
					default: context.prefill,
					get_query: () => ({ filters: { customer: context.customer } }),
					description: context.linked_vehicle
						? __("Linked document vehicle: {0}", [context.linked_vehicle])
						: undefined,
				},
			],
			(values) => this.save(frm, values.garage_vehicle),
			__("Set Vehicle"),
			__("Update")
		);
	},

	save(frm, vehicle) {
		frappe.call({
			method: "subamaz.api.vehicle.set_vehicle",
			args: { doctype: frm.doc.doctype, name: frm.doc.name, vehicle },
			freeze: true,
			callback: () => {
				frm.reload_doc();
				frappe.show_alert({ message: __("Vehicle updated"), indicator: "green" });
			},
		});
	},
};
