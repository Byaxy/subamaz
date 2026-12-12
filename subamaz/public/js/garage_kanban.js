// Copyright (c) 2026, SubaMaz Contributors
// See license.txt

// Stage is server-owned; the Garage Jobs board must not move cards by drag.
document.addEventListener(
	"dragstart",
	(event) => {
		const board = window.cur_list && window.cur_list.board_name;
		if (board !== "Garage Jobs") return;
		if (event.target.closest(".kn-card, .kanban-card-wrapper, .kanban-card")) {
			event.preventDefault();
			event.stopPropagation();
		}
	},
	true
);
