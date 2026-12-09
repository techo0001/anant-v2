"""Show "Manager Remarks" on Task as "Amendment Remarks" (or add Anant's own field)."""


def execute():
	from anant.install import setup_amendment_remarks

	setup_amendment_remarks()
