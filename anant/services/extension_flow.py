"""Who approves a request for more time, and in what order: a standard Workflow.

Anant Deadline Extension follows the workflow "Anant Deadline Extension Approval". Its states
set the request's status (Waiting for approval, Approved, Rejected, Withdrawn), and its
transitions say which roles approve or reject at each state. The ready-made one has one step: the
roles with the "decide" permission. A company that wants more steps (a head of department, then
a director) adds states and transitions in the Workflow builder, with a condition such as
doc.company == "My Company" where the chain is for one company only. Anant takes the step the
person's role (or, while they cover for someone away, that person's role) allows, and does the
rest when the request ends up Approved.

Anant keeps its own rules on top: nobody approves a request on a task they are on or were on,
and a rejection needs a reason.
"""

import re

import frappe
from frappe import _
from frappe.model.workflow import evaluate_workflow_value, is_transition_condition_satisfied

DOCTYPE = "Anant Deadline Extension"
WORKFLOW = "Anant Deadline Extension Approval"
STATE_FIELD = "workflow_state"
WAITING, APPROVED, REJECTED, WITHDRAWN = "Waiting for approval", "Approved", "Rejected", "Withdrawn"
APPROVE, REJECT, WITHDRAW = "Approve", "Reject", "Withdraw"
STATE_STYLES = {WAITING: "Warning", APPROVED: "Success", REJECTED: "Danger", WITHDRAWN: "Inverse"}
_USER_CONDITION = re.compile(r"""frappe\.session\.user\s*==\s*["']([^"']+)["']""")


def workflow():
	name = frappe.db.get_value("Workflow", {"document_type": DOCTYPE, "is_active": 1}, "name")
	return frappe.get_cached_doc("Workflow", name) if name else None


def ensure_masters():
	for state, style in STATE_STYLES.items():
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state, "style": style}).insert(
				ignore_permissions=True
			)
	for action in (APPROVE, REJECT, WITHDRAW):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)


def setup_workflow(chains: dict | None = None):
	"""Make and switch on the approval workflow when the doctype has none. chains: {company:
	[steps]} from the old per-company approval steps, each {"label", "roles" or "user"}."""
	from anant.constants import CAN_DECIDE
	from anant.services.access import roles_with

	if frappe.db.exists("Workflow", {"document_type": DOCTYPE}):
		return
	ensure_masters()
	deciders = sorted(roles_with(CAN_DECIDE)) or ["System Manager"]
	wf = frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": WORKFLOW,
			"document_type": DOCTYPE,
			"is_active": 1,
			"override_status": 0,
			"send_email_alert": 0,
			"workflow_state_field": STATE_FIELD,
		}
	)

	def state(name, status):
		if not frappe.db.exists("Workflow State", name):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": name, "style": "Warning"}).insert(
				ignore_permissions=True
			)
		if name not in [s.state for s in wf.states]:
			wf.append(
				"states",
				{"state": name, "doc_status": "0", "allow_edit": "System Manager", "update_field": "status", "update_value": status},
			)

	def step(from_state, to_state, roles=(), user=None, company=None):
		conditions = []
		if company:
			conditions.append(f"doc.company == {company!r}")
		if user:
			conditions.append(f"frappe.session.user == {user!r}")
			roles = ["Desk User"]
		for role in roles or deciders:
			for action, nxt in ((APPROVE, to_state), (REJECT, REJECTED)):
				wf.append(
					"transitions",
					{
						"state": from_state,
						"action": action,
						"next_state": nxt,
						"allowed": role,
						"allow_self_approval": 1,
						"condition": " and ".join(conditions) or None,
					},
				)

	state(WAITING, WAITING)
	for name in (APPROVED, REJECTED, WITHDRAWN):
		state(name, name)
	others = []
	for company, steps in (chains or {}).items():
		others.append(company)
		current = WAITING
		for idx, s in enumerate(steps):
			last = idx == len(steps) - 1
			nxt = APPROVED if last else f"{steps[idx + 1]['label']} ({company})"
			if not last:
				state(nxt, WAITING)
			step(current, nxt, s.get("roles") or (), s.get("user"), company)
			current = nxt
	# every other company: one step, the roles that decide
	if others:
		for row in [*deciders]:
			for action, nxt in ((APPROVE, APPROVED), (REJECT, REJECTED)):
				wf.append(
					"transitions",
					{
						"state": WAITING,
						"action": action,
						"next_state": nxt,
						"allowed": row,
						"allow_self_approval": 1,
						"condition": f"doc.company not in {tuple(others)!r}",
					},
				)
	else:
		step(WAITING, APPROVED)
	# the person who asked may withdraw while it waits, at any step
	for s in [s.state for s in wf.states if s.update_value == WAITING]:
		wf.append(
			"transitions",
			{
				"state": s,
				"action": WITHDRAW,
				"next_state": WITHDRAWN,
				"allowed": "Desk User",
				"allow_self_approval": 1,
				"condition": "doc.requested_by == frappe.session.user",
			},
		)
	wf.flags.ignore_permissions = True
	wf.insert()


def on_workflow_update(doc, method=None):
	"""Workflow hook: roles a site adds to the approval workflow can read the requests they act on."""
	if doc.document_type != DOCTYPE or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	from anant.install import setup_request_read_access

	frappe.clear_document_cache("Workflow", doc.name)
	setup_request_read_access()


# ---------------------------------------------------------------- who may act, and acting


def transitions_for(doc, roles) -> list:
	"""The transitions the workflow offers from the request's state to someone with `roles`."""
	wf = workflow()
	if not wf:
		return []
	state = doc.get(STATE_FIELD) or WAITING
	roles = set(roles)
	return [
		t for t in wf.transitions if t.state == state and t.allowed in roles and is_transition_condition_satisfied(t, doc)
	]


def _final_status(wf, next_state) -> str | None:
	row = next((s for s in wf.states if s.state == next_state), None)
	return row.update_value if row and row.update_field == "status" else None


def pick(doc, roles, approve: bool):
	"""The approve (or reject) transition `roles` may take now, or None."""
	wf = workflow()
	if not wf:
		return None
	for t in transitions_for(doc, roles):
		status = _final_status(wf, t.next_state)
		if t.action == WITHDRAW or status == WITHDRAWN:
			continue
		if approve and status != REJECTED:
			return t
		if not approve and status == REJECTED:
			return t
	return None


def users_who_can_act(doc) -> list[str]:
	"""Who the current step waits on: people with a role its transitions allow (a transition for
	one named person counts that person only)."""
	wf = workflow()
	if not wf:
		return []
	state = doc.get(STATE_FIELD) or WAITING
	roles, named = set(), set()
	for t in wf.transitions:
		if t.state != state or t.action == WITHDRAW:
			continue
		match = _USER_CONDITION.search(t.condition or "")
		if match:
			probe = frappe._dict(t.as_dict(), condition=_USER_CONDITION.sub("True", t.condition))
			if is_transition_condition_satisfied(probe, doc):
				named.add(match.group(1))
			continue
		if is_transition_condition_satisfied(t, doc):
			roles.add(t.allowed)
	users = (
		set(
			frappe.get_all(
				"User",
				filters={"enabled": 1, "user_type": "System User", "name": ["in", list(named)]},
				pluck="name",
			)
		)
		if named
		else set()
	)
	if roles:
		users |= set(
			frappe.get_all(
				"User",
				filters={"enabled": 1, "user_type": "System User", "name": ["in", _users_with_roles(roles) or [""]]},
				pluck="name",
			)
		)
	users.discard("Guest")
	users.discard("Administrator")
	return sorted(users)


def _users_with_roles(roles) -> list[str]:
	if "Desk User" in roles:
		return frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"}, pluck="name")
	return frappe.get_all("Has Role", filters={"parenttype": "User", "role": ["in", list(roles)]}, pluck="parent", distinct=True)


def run(doc, transition):
	"""Take `transition` on the request, as the standard workflow does: the next state, the field
	it sets, a Workflow comment on the timeline. The checks (who may act) were made by the caller;
	the record itself is changed only by Anant (its role permissions are read only)."""
	wf = workflow()
	doc.set(wf.workflow_state_field, transition.next_state)
	row = next(s for s in wf.states if s.state == transition.next_state)
	if row.update_field:
		doc.set(row.update_field, evaluate_workflow_value(row.update_value, row.evaluate_as_expression, doc))
	doc.save(ignore_permissions=True)
	doc.add_comment("Workflow", _(transition.next_state))
	return doc


def step_label(doc) -> str:
	"""The step a waiting request is at, in the workflow's own words."""
	return _(doc.get(STATE_FIELD) or WAITING)
