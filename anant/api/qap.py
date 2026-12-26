"""Whitelisted endpoints for Anant Quality Plans (QAP) and multi-party witness verification."""

import frappe
from frappe.utils import cint

from anant.services import checks, qap


@frappe.whitelist(methods=["GET"])
def download_sample_csv() -> dict:
	"""Return a ready-to-fill CSV template for QAP uploads."""
	return {
		"filename": "anant_qap_template.csv",
		"content": qap.sample_csv_content(),
	}


@frappe.whitelist(methods=["POST"])
def import_points(plan: str, file_url: str | None = None, replace: int = 1) -> dict:
	"""Import QAP check points from an attached .xlsx or .csv file."""
	return qap.import_points_from_file(plan, file_url=file_url, replace=bool(cint(replace)))


@frappe.whitelist(methods=["POST"])
def submit_plan(plan: str) -> dict:
	doc = qap.submit_plan(plan)
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def approve_plan(plan: str, remarks: str | None = None) -> dict:
	return qap.approve_plan(plan, remarks=remarks)


@frappe.whitelist(methods=["POST"])
def request_revision(plan: str, remarks: str) -> dict:
	doc = qap.request_revision(plan, remarks=remarks)
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def create_revision(plan: str) -> dict:
	doc = qap.create_revision(plan)
	return {"name": doc.name, "revision_no": doc.revision_no, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def convert_to_templates(plan: str, plan_open_tasks: int = 0) -> dict:
	names = qap.convert_to_templates(plan, plan_open_tasks=bool(cint(plan_open_tasks)))
	return {"plan": plan, "templates": names}


@frappe.whitelist(methods=["POST"])
def witness_sign_off(
	inspection: str,
	party_type: str,
	decision: str,
	remarks: str | None = None,
	row_name: str | None = None,
) -> dict:
	"""Record a multi-party (Own Team / Customer / TPI / Vendor) witness sign-off."""
	check = checks.sign_off_witness(
		inspection,
		party_type=party_type,
		decision=decision,
		remarks=remarks,
		row_name=row_name,
	)
	return {"name": check.name, "status": check.status}
