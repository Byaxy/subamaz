import frappe
from frappe import _
from frappe.model.document import Document


class GarageFinding(Document):
	def validate(self):
		if self.result == "Red" and not (self.reading or self.notes or self.finding):
			frappe.throw(_("A red inspection result needs a reading or note."))
