// Copyright (c) 2026, SubaMaz Contributors
// For license information, please see license.txt

frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.garage_vehicle) return;
		if (frm.layout?.select_tab) frm.layout.select_tab("garage_tab");
		render_headline(frm);
		render_actions(frm);
		render_tasks(frm);
		if (frm.doc.technician) {
			frappe.db.get_value("Employee", frm.doc.technician, "employee_name").then((r) => {
				if (r.message && r.message.employee_name)
					frm.set_df_property("technician", "description", r.message.employee_name);
			});
		}
	},
});

function render_headline(frm) {
	if (!frm.dashboard?.set_headline) return;
	const parts = frm.doc.waiting_parts ? __(" · Waiting parts") : "";
	const outstanding = flt(frm.doc.total_outstanding_amount)
		? ` · ${__("Outstanding")}: ${format_currency(frm.doc.total_outstanding_amount)}`
		: "";
	frm.dashboard.set_headline(
		`<div class="text-muted small">${frappe.utils.escape_html(
			frm.doc.garage_vehicle || ""
		)} · ${frappe.utils.escape_html(frm.doc.garage_stage || "")} · ${__(
			"Technician"
		)}: ${frappe.utils.escape_html(
			frm.doc.technician || __("Unassigned")
		)}${parts} · ${frappe.utils.escape_html(
			frm.doc.payment_status || __("Unpaid")
		)}${outstanding}</div>`,
		"blue"
	);
}

function render_actions(frm) {
	subamaz.garage.manifest(frm.doc.name).then((actions) => {
		frm.clear_custom_buttons();
		const visible = actions.filter((action) => action.visible);
		const primary =
			visible.find((action) => action.primary && action.enabled) ||
			visible.find((action) => action.enabled);
		if (primary) {
			frm.page.set_primary_action(primary.label, () => {
				if (primary.enabled) run_action(frm, primary);
				else frappe.msgprint(primary.blocking_reason || __("Not available"));
			});
		}
		visible
			.filter((action) => action !== primary)
			.forEach((action) => {
				const group = action.group === "Manager" ? __("Manager") : __("Garage");
				frm.add_custom_button(
					action.label,
					() => {
						if (action.enabled)
							subamaz.garage.require_saved(frm, () => run_action(frm, action));
						else frappe.msgprint(action.blocking_reason || __("Not available"));
					},
					group
				);
			});
		add_print_buttons(frm);
	});
}

function add_print_buttons(frm) {
	const stage = frm.doc.garage_stage;
	const formats = [];
	if (["Received", "Check-up", "Quoted"].includes(stage))
		formats.push("Garage Check-up Report");
	if (["Approved", "In Repair", "Quality Check", "Ready", "Delivered"].includes(stage))
		formats.push("Garage Job Card");
	if (["Ready", "Delivered"].includes(stage)) formats.push("Garage Gate Pass");
	formats.forEach((format) =>
		frm.add_custom_button(
			format,
			() => frappe.utils.print("Project", frm.doc.name, format),
			__("Print")
		)
	);
}

function run_action(frm, action) {
	const dispatch = {
		start_checkup: () => call(frm, "start_checkup", {}, close_message(frm)),
		make_quotation: () => new_quotation(frm, "Repair"),
		open_draft_quotation: () => new_quotation(frm, "Repair"),
		extra_quotation: () => new_quotation(frm, "Extra Work"),
		open_extra_draft: () => new_quotation(frm, "Extra Work"),
		apply_service_template: () => service_template_dialog(frm),
		apply_inspection_template: () => inspection_template_dialog(frm),
		add_findings_to_quotation: () => findings_quotation_dialog(frm),
		open_warranty_claim: () => {
			if (frm.doc.warranty_claim)
				frappe.set_route("Form", "Warranty Claim", frm.doc.warranty_claim);
		},
		send_quotation: () => send_dialog(frm),
		approve: () => approve_dialog(frm),
		decline: () => decline_dialog(frm),
		cancel_checkin: () => cancel_checkin(frm),
		start_work: () => start_work_dialog(frm),
		add_task: () => add_task_dialog(frm),
		save_work_items: () => workshop_dialog(frm),
		work_done: () => work_done(frm),
		qc_pass: () => qc_pass(frm),
		qc_fail: () => qc_fail(frm),
		checkup_fee_invoice: () => fee_dialog(frm),
		waive_fee: () => waive_fee(frm),
		receive_deposit: () => deposit_dialog(frm),
		buy_part: () => buy_part_dialog(frm),
		request_parts: () => parts_dialog(frm, "request_parts"),
		issue_parts: () => parts_dialog(frm, "issue_parts"),
		return_parts: () => return_parts_dialog(frm),
		log_time: () => log_time_dialog(frm),
		make_invoice: () => make_invoice(frm),
		receive_payment: () => receive_payment_dialog(frm),
		make_receipt: () => receipt_dialog(frm),
		stop_job: () => stop_job(frm),
		hand_over: () => handover_dialog(frm),
		release_credit: () => release_credit(frm),
		reopen: () => reopen_job(frm),
		save_checkup: () => checkup_dialog(frm),
	};
	const handler = dispatch[action.name];
	if (handler) handler();
	else frappe.msgprint(__("No action handler for {0}", [action.name]));
}

function call(frm, method, args, on_success) {
	frappe.call({
		method: `subamaz.api.garage.${method}`,
		args: { project: frm.doc.name, ...args },
		freeze: true,
		callback: (r) => {
			if (r.exc) return;
			frm.reload_doc();
			if (on_success) on_success(r.message || {});
		},
	});
}

function close_message(frm) {
	return () => frappe.show_alert({ message: __("Updated"), indicator: "green" });
}

function new_quotation(frm, billing_type) {
	call(
		frm,
		"new_draft_quotation",
		{ billing_type },
		(message) => {
			if (message.quotation)
				subamaz.garage.open_created(frm, "Quotation", message.quotation);
		}
	);
}

function send_dialog(frm) {
	frappe.prompt(
		[quotation_field(frm)],
		(values) => call(frm, "send_quotation", { quotation: values.quotation }),
		__("Submit Quotation"),
		__("Submit")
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

function quotation_field(frm) {
	return {
		fieldname: "quotation",
		fieldtype: "Link",
		options: "Quotation",
		label: __("Quotation"),
		reqd: 1,
		get_query: () => ({ filters: { project: frm.doc.name, docstatus: ["in", [0, 1]] } }),
	};
}

function cancel_checkin(frm) {
	frappe.confirm(__("Cancel this check-in? This cannot be undone."), () =>
		call(frm, "cancel_checkin", {})
	);
}

function start_work_dialog(frm) {
	const team = (frm.doc.garage_technicians || []).map((row) => ({
		employee: row.employee,
		primary: row.primary,
		planned_hours: row.planned_hours,
	}));
	if (!team.length && frm.doc.technician) {
		team.push({ employee: frm.doc.technician, primary: 1, planned_hours: 0 });
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Start Work"),
		size: "large",
		fields: [
			{
				fieldname: "technicians",
				fieldtype: "Table",
				label: __("Technicians"),
				in_place_edit: true,
				fields: [
					{
						fieldname: "employee",
						fieldtype: "Link",
						options: "Employee",
						label: __("Technician"),
						in_list_view: 1,
						reqd: 1,
						get_query: () => ({ filters: { status: "Active" } }),
					},
					{ fieldname: "primary", fieldtype: "Check", label: __("Primary"), in_list_view: 1 },
					{ fieldname: "planned_hours", fieldtype: "Float", label: __("Planned Hours"), in_list_view: 1 },
				],
				data: team,
			},
		],
		primary_action_label: __("Start Work"),
		primary_action(values) {
			const rows = (values.technicians || []).filter((row) => row.employee);
			if (!rows.length) {
				frappe.msgprint(__("Assign at least one technician."));
				return;
			}
			call(frm, "start_work", { technicians: rows }, () => dialog.hide());
		},
	});
	dialog.show();
}

function add_task_dialog(frm) {
	const team = (frm.doc.garage_technicians || []).map((row) => ({
		employee: row.employee,
		primary: row.primary,
		planned_hours: row.planned_hours,
	}));
	if (!team.length && frm.doc.technician) {
		team.push({ employee: frm.doc.technician, primary: 1, planned_hours: 0 });
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Add Garage Task"),
		size: "large",
		fields: [
			{ fieldname: "subject", fieldtype: "Data", label: __("Task"), reqd: 1 },
			{ fieldname: "description", fieldtype: "Small Text", label: __("Details") },
			{ fieldname: "planned_hours", fieldtype: "Float", label: __("Planned Hours") },
			{ fieldname: "qc_required", fieldtype: "Check", label: __("Requires Review") },
			{
				fieldname: "technicians",
				fieldtype: "Table",
				label: __("Technicians"),
				in_place_edit: true,
				fields: [
					{
						fieldname: "employee",
						fieldtype: "Link",
						options: "Employee",
						label: __("Technician"),
						in_list_view: 1,
						get_query: () => ({ filters: { status: "Active" } }),
					},
					{ fieldname: "primary", fieldtype: "Check", label: __("Primary"), in_list_view: 1 },
				],
				data: team,
			},
		],
		primary_action_label: __("Add Task"),
		primary_action(values) {
			frappe.call({
				method: "subamaz.api.garage.add_task",
				args: {
					project: frm.doc.name,
					subject: values.subject,
					description: values.description,
					planned_hours: values.planned_hours,
					qc_required: values.qc_required,
					technicians: (values.technicians || []).filter((row) => row.employee),
				},
				freeze: true,
				callback: (r) => {
					dialog.hide();
					if (r.message && r.message.task)
						frappe.set_route("Form", "Task", r.message.task);
					else frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

function render_tasks(frm) {
	const field = frm.fields_dict && frm.fields_dict.garage_tasks_html;
	if (!field || !frm.doc.name) return;
	frappe.call({
		method: "subamaz.api.garage.get_project_tasks",
		args: { project: frm.doc.name },
	}).then((r) => {
		const rows = r.message || [];
		if (!rows.length) {
			field.$wrapper.html(`<p class="text-muted">${__("No garage tasks yet.")}</p>`);
			return;
		}
		const html = rows
			.map((row) => {
				const tech = (row.technicians || []).join(", ") || row.garage_primary_technician || "";
				return `<tr>
					<td><a href="/app/task/${encodeURIComponent(row.name)}">${frappe.utils.escape_html(row.subject || row.name)}</a></td>
					<td>${frappe.utils.escape_html(row.status || "")}</td>
					<td>${frappe.utils.escape_html(tech)}</td>
					<td>${frappe.utils.escape_html(row.garage_work_done || "")}</td>
				</tr>`;
			})
			.join("");
		field.$wrapper.html(`<table class="table table-bordered table-sm">
			<thead><tr><th>${__("Task")}</th><th>${__("Status")}</th><th>${__("Technicians")}</th><th>${__("Work Done")}</th></tr></thead>
			<tbody>${html}</tbody></table>`);
	});
}

function workshop_dialog(frm) {
	frappe.call({
		method: "subamaz.api.garage.get_workshop_rows",
		args: { project: frm.doc.name },
	}).then((r) => {
		const data = r.message || {};
		const dialog = new frappe.ui.Dialog({
			title: __("Workshop"),
			size: "large",
			fields: [
				{
					fieldname: "rows",
					fieldtype: "Table",
					label: __("Work Items"),
					in_place_edit: !data.editable,
					fields: [
						{ fieldname: "description", fieldtype: "Small Text", label: __("Description"), in_list_view: 1, read_only: 1 },
						{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), in_list_view: 1 },
						{ fieldname: "done", fieldtype: "Check", label: __("Done"), in_list_view: 1 },
					],
					data: data.work_items || [],
				},
			],
			primary_action_label: __("Save Work"),
			primary_action(values) {
				const rows = (values.rows || []).map((row) => ({
					name: row.name,
					qty: row.qty,
					done: row.done,
				}));
				frappe.call({
					method: "subamaz.api.garage.save_work_items",
					args: { project: frm.doc.name, work_items: rows },
					freeze: true,
					callback: () => {
						dialog.hide();
						frm.reload_doc();
					},
				});
			},
		});
		dialog.show();
	});
}

function work_done(frm) {
	frappe.confirm(__("Mark all work as done and send the job to quality check?"), () =>
		call(frm, "work_done", { work_items: frm.doc.work_items })
	);
}

function qc_pass(frm) {
	frappe.confirm(__("Pass the quality check?"), () => call(frm, "qc_pass", {}));
}

function qc_fail(frm) {
	frappe.prompt(
		[{ fieldname: "qc_notes", fieldtype: "Small Text", label: __("Failure Note"), reqd: 1 }],
		(values) => call(frm, "qc_fail", { qc_notes: values.qc_notes }),
		__("QC Fail"),
		__("Fail")
	);
}

function checkup_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Check-up"),
		size: "large",
		fields: [
			{ fieldname: "test_drive_done", fieldtype: "Check", label: __("Test Drive Done"), default: frm.doc.test_drive_done },
			{ fieldname: "inspection_done", fieldtype: "Check", label: __("Inspection Done"), default: frm.doc.inspection_done },
			{ fieldname: "computer_diagnosis_done", fieldtype: "Check", label: __("Computer Diagnosis Done"), default: frm.doc.computer_diagnosis_done },
			{ fieldname: "diagnosis_summary", fieldtype: "Text", label: __("Diagnosis Summary"), default: frm.doc.diagnosis_summary },
		],
		primary_action_label: __("Save"),
		primary_action(values) {
			call(frm, "save_checkup", { values }, () => dialog.hide());
		},
	});
	dialog.show();
}

function fee_dialog(frm) {
	frappe.prompt(
		[{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), reqd: 1 }],
		(values) => call(frm, "checkup_fee_invoice", { rate: values.rate }),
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
				get_query: () => ({ filters: { project: frm.doc.name, docstatus: 1 } }),
			},
			{ fieldname: "amount", fieldtype: "Currency", label: __("Amount"), reqd: 1 },
			{ fieldname: "mode_of_payment", fieldtype: "Link", options: "Mode of Payment", label: __("Mode of Payment"), reqd: 1 },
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

function parts_dialog(frm, method) {
	const mode = method === "request_parts" ? "request" : "issue";
	frappe.call({
		method: "subamaz.api.garage.get_part_rows",
		args: { project: frm.doc.name, mode },
	}).then((r) => {
		const rows = r.message || [];
		if (!rows.length) {
			frappe.msgprint(
				mode === "issue"
					? __("No stock work items are pending issue.")
					: __("No stock work items are pending request.")
			);
			return;
		}
		const fields = [];
		if (method === "request_parts") {
			fields.push({
				fieldname: "request_type",
				fieldtype: "Select",
				label: __("Request Type"),
				options: ["Material Issue", "Purchase"],
				default: "Material Issue",
				reqd: 1,
			});
		}
		const consumed = method === "request_parts"
			? { fieldname: "requested_qty", fieldtype: "Float", label: __("Requested"), in_list_view: 1, read_only: 1 }
			: { fieldname: "issued_qty", fieldtype: "Float", label: __("Issued"), in_list_view: 1, read_only: 1 };
		fields.push({
			fieldname: "rows",
			fieldtype: "Table",
			label: __("Stock Work Items"),
			in_place_edit: true,
			fields: [
				{ fieldname: "description", fieldtype: "Small Text", label: __("Description"), in_list_view: 1, read_only: 1 },
				{ fieldname: "item_code", fieldtype: "Data", label: __("Item"), in_list_view: 1, read_only: 1 },
				{ fieldname: "required_qty", fieldtype: "Float", label: __("Required"), in_list_view: 1, read_only: 1 },
				consumed,
				{ fieldname: "pending_qty", fieldtype: "Float", label: __("Pending"), in_list_view: 1, read_only: 1 },
				{ fieldname: "available_qty", fieldtype: "Float", label: __("Available"), in_list_view: 1, read_only: 1 },
				{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), in_list_view: 1 },
				{ fieldname: "work_item", fieldtype: "Data", label: __("Work Item") },
				{ fieldname: "sales_order_item", fieldtype: "Data", label: __("SO Item") },
			],
			data: rows.map((row) => ({ ...row, qty: row.pending_qty })),
		});
		const dialog = new frappe.ui.Dialog({
			title: method === "request_parts" ? __("Request Parts (Optional)") : __("Issue Parts"),
			size: "large",
			fields: fields,
			primary_action_label: __("Submit"),
			primary_action(values) {
				const selected = (values.rows || [])
					.filter((row) => flt(row.qty) > 0)
					.map((row) => ({ work_item: row.work_item, qty: row.qty }));
				if (!selected.length) {
					frappe.msgprint(__("Set a quantity on at least one work item."));
					return;
				}
				const args = { rows: selected };
				if (method === "request_parts") args.request_type = values.request_type;
				call(frm, method, args, (message) => {
					dialog.hide();
					if (message.material_request)
						subamaz.garage.open_created(
							frm,
							"Material Request",
							message.material_request
						);
					if (message.stock_entry)
						subamaz.garage.open_created(frm, "Stock Entry", message.stock_entry);
				});
			},
		});
		dialog.show();
	});
}

function service_template_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "template",
				fieldtype: "Link",
				options: "Garage Service Template",
				label: __("Service Template"),
				reqd: 1,
				get_query: () => ({ filters: { active: 1 } }),
			},
		],
		(values) =>
			call(frm, "apply_service_template", values, (message) => {
				if (message.quotation)
					subamaz.garage.open_created(frm, "Quotation", message.quotation);
			}),
		__("Apply Service Template")
	);
}

function inspection_template_dialog(frm) {
	frappe.prompt(
		[
			{
				fieldname: "template",
				fieldtype: "Link",
				options: "Garage Inspection Template",
				label: __("Inspection Template"),
				reqd: 1,
				get_query: () => ({ filters: { active: 1 } }),
			},
		],
		(values) => call(frm, "apply_inspection_template", values),
		__("Apply Inspection Template")
	);
}

function findings_quotation_dialog(frm) {
	const findings = (frm.doc.findings || []).map((row) => ({
		name: row.name,
		checkpoint: row.checkpoint || row.finding,
		result: row.result,
		selected: row.recommended_item || row.recommended_part ? 1 : 0,
	}));
	frappe.call({
		method: "frappe.client.get_list",
		args: {
			doctype: "Quotation",
			filters: { project: frm.doc.name, docstatus: 0 },
			fields: ["name"],
			limit_page_length: 20,
		},
	}).then((r) => {
		const drafts = r.message || [];
		const dialog = new frappe.ui.Dialog({
			title: __("Add Findings to Quotation"),
			size: "large",
			fields: [
				{
					fieldname: "quotation",
					fieldtype: "Link",
					options: "Quotation",
					label: __("Draft Quotation"),
					reqd: 1,
					default: drafts.length ? drafts[0].name : undefined,
					get_query: () => ({ filters: { project: frm.doc.name, docstatus: 0 } }),
				},
				{
					fieldname: "rows",
					fieldtype: "Table",
					label: __("Findings"),
					in_place_edit: true,
					fields: [
						{ fieldname: "checkpoint", fieldtype: "Data", label: __("Finding"), in_list_view: 1, read_only: 1 },
						{ fieldname: "result", fieldtype: "Data", label: __("Result"), in_list_view: 1, read_only: 1 },
						{ fieldname: "selected", fieldtype: "Check", label: __("Add"), in_list_view: 1 },
					],
					data: findings,
				},
			],
			primary_action_label: __("Add"),
			primary_action(values) {
				const names = (values.rows || [])
					.filter((row) => row.selected)
					.map((row) => row.name);
				if (!names.length) {
					frappe.msgprint(__("Select at least one finding."));
					return;
				}
				call(
					frm,
					"add_findings_to_quotation",
					{ quotation: values.quotation, findings: names },
					() => {
						dialog.hide();
						subamaz.garage.open_created(frm, "Quotation", values.quotation);
					}
				);
			},
		});
		dialog.show();
	});
}

function return_parts_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Return Parts"),
		size: "large",
		fields: [
			{
				fieldname: "source_stock_entry",
				fieldtype: "Link",
				options: "Stock Entry",
				label: __("Material Issue"),
				reqd: 1,
				get_query: () => ({ filters: { project: frm.doc.name, docstatus: 1, purpose: "Material Issue" } }),
				onchange: () => load_return_rows(dialog),
			},
			{
				fieldname: "rows",
				fieldtype: "Table",
				label: __("Return Rows"),
				in_place_edit: true,
				fields: [
					{ fieldname: "item_code", fieldtype: "Data", label: __("Item"), in_list_view: 1, read_only: 1 },
					{ fieldname: "issued_qty", fieldtype: "Float", label: __("Issued"), in_list_view: 1, read_only: 1 },
					{ fieldname: "returned_qty", fieldtype: "Float", label: __("Returned"), in_list_view: 1, read_only: 1 },
					{ fieldname: "returnable_qty", fieldtype: "Float", label: __("Returnable"), in_list_view: 1, read_only: 1 },
					{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), in_list_view: 1 },
					{ fieldname: "work_item", fieldtype: "Data", label: __("Work Item") },
				],
			},
		],
		primary_action_label: __("Return"),
		primary_action(values) {
			const rows = (values.rows || [])
				.filter((row) => flt(row.qty) > 0)
				.map((row) => ({ item_code: row.item_code, work_item: row.work_item, qty: row.qty }));
			if (!rows.length) {
				frappe.msgprint(__("Set a return quantity on at least one row."));
				return;
			}
			frappe.call({
				method: "subamaz.api.garage.return_parts",
				args: { source_stock_entry: values.source_stock_entry, rows },
				freeze: true,
				callback: (r) => {
					dialog.hide();
					if (r.message && r.message.stock_entry)
						subamaz.garage.open_created(
							frm,
							"Stock Entry",
							r.message.stock_entry
						);
					else frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

function load_return_rows(dialog) {
	const source = dialog.get_value("source_stock_entry");
	if (!source) return;
	frappe.call({
		method: "subamaz.api.garage.get_return_rows",
		args: { source_stock_entry: source },
	}).then((r) => {
		const rows = (r.message || []).map((row) => ({ ...row, qty: row.returnable_qty }));
		const grid = dialog.fields_dict.rows.grid;
		grid.df.data = rows;
		grid.refresh();
	});
}

function log_time_dialog(frm) {
	const is_technician = frappe.user.has_role("Garage Technician");
	frappe.db
		.get_value("Employee", { user_id: frappe.session.user }, "name")
		.then((r) => {
			const own = r.message && r.message.name;
			const default_employee = is_technician
				? own
				: frm.doc.technician || own;
			const dialog = new frappe.ui.Dialog({
				title: __("Log Time"),
				fields: [
					{
						fieldname: "task",
						fieldtype: "Link",
						options: "Task",
						label: __("Task"),
						reqd: 1,
						get_query: () => ({ filters: { project: frm.doc.name, garage_task: 1 } }),
						onchange: () => {
							const task = dialog.get_value("task");
							if (!task || is_technician) return;
							frappe.db.get_value("Task", task, "garage_primary_technician").then((res) => {
								const tech = res.message && res.message.garage_primary_technician;
								if (tech) dialog.set_value("employee", tech);
							});
						},
					},
					{
						fieldname: "employee",
						fieldtype: "Link",
						options: "Employee",
						label: __("Employee"),
						reqd: 1,
						read_only: is_technician ? 1 : 0,
						default: default_employee,
						get_query: () => ({ filters: { status: "Active" } }),
					},
					{ fieldname: "hours", fieldtype: "Float", label: __("Hours"), reqd: 1 },
					{ fieldname: "notes", fieldtype: "Small Text", label: __("Notes") },
				],
				primary_action_label: __("Log Time"),
				primary_action(values) {
					frappe.call({
						method: "subamaz.api.garage.log_time",
						args: { project: frm.doc.name, ...values },
						freeze: true,
						callback: (r) => {
							dialog.hide();
							if (r.message && r.message.timesheet)
								subamaz.garage.open_created(
									frm,
									"Timesheet",
									r.message.timesheet
								);
							else frm.reload_doc();
						},
					});
				},
			});
			dialog.show();
		});
}

function buy_part_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Buy Part"),
		fields: [
			{ fieldname: "supplier", fieldtype: "Link", options: "Supplier", label: __("Supplier"), reqd: 1 },
			{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Item"), reqd: 1 },
			{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), default: 1, reqd: 1 },
			{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), reqd: 1 },
			{ fieldname: "update_stock", fieldtype: "Check", label: __("Update Stock") },
			{ fieldname: "is_paid", fieldtype: "Check", label: __("Is Paid") },
			{ fieldname: "warehouse", fieldtype: "Link", options: "Warehouse", label: __("Warehouse"), depends_on: "eval:doc.update_stock" },
			{ fieldname: "mode_of_payment", fieldtype: "Link", options: "Mode of Payment", label: __("Mode of Payment"), depends_on: "eval:doc.is_paid" },
		],
		primary_action_label: __("Create Purchase Invoice"),
		primary_action(values) {
			call(frm, "buy_part", values, (message) => {
				dialog.hide();
				if (message.purchase_invoice)
					subamaz.garage.open_created(
						frm,
						"Purchase Invoice",
						message.purchase_invoice
					);
			});
		},
	});
	dialog.show();
}

function stop_job(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "stop_job", { reason: values.reason }),
		__("Stop Job"),
		__("Stop")
	);
}

function make_invoice(frm) {
	call(frm, "make_invoice", {}, (message) => {
		if (message.sales_invoice)
			subamaz.garage.open_created(frm, "Sales Invoice", message.sales_invoice);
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
				get_query: () => ({ filters: { project: frm.doc.name, docstatus: 1, outstanding_amount: [">", 0] } }),
				onchange: () => {
					const invoice = dialog.get_value("sales_invoice");
					if (!invoice) {
						dialog.set_value("amount", 0);
						return;
					}
					frappe.db
						.get_value("Sales Invoice", invoice, "outstanding_amount")
						.then((r) => {
							const outstanding = (r.message && r.message.outstanding_amount) || 0;
							dialog.set_value("amount", outstanding);
						});
				},
			},
			{
				fieldname: "amount",
				fieldtype: "Currency",
				label: __("Amount"),
				description: __("Defaults to outstanding; edit for a partial payment."),
			},
			{ fieldname: "mode_of_payment", fieldtype: "Link", options: "Mode of Payment", label: __("Mode of Payment"), reqd: 1 },
			{ fieldname: "reference_no", fieldtype: "Data", label: __("Reference No") },
		],
		primary_action_label: __("Receive"),
		primary_action(values) {
			call(frm, "receive_payment", values, (message) => {
				dialog.hide();
				if (message.payment_entry)
					frappe.set_route("Form", "Payment Entry", message.payment_entry);
			});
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
					filters: { project: frm.doc.name, docstatus: 1, payment_type: "Receive", custom_receipt: ["is", "not set"] },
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
			call(frm, "hand_over", values, () => dialog.hide());
		},
	});
	dialog.show();
}

function waive_fee(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "waive_fee", { reason: values.reason }),
		__("Waive Fee"),
		__("Waive")
	);
}

function release_credit(frm) {
	frappe.prompt(
		[{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
		(values) => call(frm, "release_credit", { reason: values.reason }),
		__("Release on Credit"),
		__("Release")
	);
}

function reopen_job(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Reopen Job"),
		fields: [
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
			{ fieldname: "stage", fieldtype: "Select", label: __("Reopen Into"), options: ["In Repair", "Ready"], default: "In Repair", reqd: 1 },
		],
		primary_action_label: __("Reopen"),
		primary_action(values) {
			call(frm, "reopen", values, () => dialog.hide());
		},
	});
	dialog.show();
}
