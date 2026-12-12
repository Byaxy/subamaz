# Copyright (c) 2026, SubaMaz Contributors
# See license.txt

from subamaz.api.reports import report_result


def execute(filters=None):
	return report_result('Technician Utilization & Efficiency', filters)
