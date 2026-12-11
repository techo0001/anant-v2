"""Names Anant uses everywhere. Code checks duties, never role names (see services/duties.py)."""

# Built-in roles. They are only the starting set: administrators can map any role to a duty.
ROLE_ADMIN = "Anant Administrator"
ROLE_PM = "Anant Project Manager"
ROLE_REVIEWER = "Anant Reviewer"
ROLE_QUALITY = "Anant Quality Inspector"
ROLE_SAFETY = "Anant Safety Officer"
ROLE_MEMBER = "Anant Team Member"
ROLE_VIEWER = "Anant Viewer"
ROLE_QUALITY_MGR = "Anant Quality Manager"
ROLE_SAFETY_MGR = "Anant Safety Manager"
ANANT_ROLES = (
	ROLE_ADMIN,
	ROLE_PM,
	ROLE_REVIEWER,
	ROLE_QUALITY,
	ROLE_SAFETY,
	ROLE_MEMBER,
	ROLE_VIEWER,
	ROLE_QUALITY_MGR,
	ROLE_SAFETY_MGR,
)
# ERPNext / site roles that hold the assurance-manager duties when the site has them.
ERP_QUALITY_MGR = "Quality Manager"
ERP_SAFETY_MGR = "Safety Manager"

# Duties. The labels are what users see in Anant Settings.
DUTY_SETUP = "Manage Anant setup"
DUTY_DECIDE = "Decide on reviews and approve requests"
DUTY_REVIEW = "Review submitted work"
DUTY_QUALITY = "Carry out quality inspections"
DUTY_SAFETY = "Carry out safety inspections"
DUTY_WORK = "Work on tasks"
DUTY_REPORTS = "View reports"
DUTY_MANAGE_QUALITY = "Manage quality inspections"
DUTY_MANAGE_SAFETY = "Manage safety inspections"
DUTY_ASSIGN = "Assign task users"
DUTY_HANDOVER = "Nominate hand over"
DUTIES = (
	DUTY_SETUP,
	DUTY_DECIDE,
	DUTY_REVIEW,
	DUTY_QUALITY,
	DUTY_SAFETY,
	DUTY_WORK,
	DUTY_REPORTS,
	DUTY_MANAGE_QUALITY,
	DUTY_MANAGE_SAFETY,
	DUTY_ASSIGN,
	DUTY_HANDOVER,
)

# ERPNext's own project roles are mapped too, so people who already use Projects can use Anant
# straight after install. Administrators can change all of this in Anant Setup.
ERPNEXT_DUTY_ROLES = {
	DUTY_DECIDE: ["Projects Manager"],
	DUTY_REVIEW: ["Projects Manager"],
	DUTY_QUALITY: [ERP_QUALITY_MGR],
	DUTY_SAFETY: [ERP_SAFETY_MGR],
	DUTY_WORK: ["Projects User", "Projects Manager"],
	DUTY_REPORTS: ["Projects Manager", ERP_QUALITY_MGR, ERP_SAFETY_MGR],
	DUTY_MANAGE_QUALITY: [ERP_QUALITY_MGR],
	DUTY_MANAGE_SAFETY: [ERP_SAFETY_MGR],
	DUTY_ASSIGN: ["Projects Manager"],
	DUTY_HANDOVER: ["Projects Manager"],
}

DEFAULT_DUTY_ROLES = {
	DUTY_SETUP: [ROLE_ADMIN, "System Manager"],
	# administrators approve requests and decide reviews too (they run the site)
	DUTY_DECIDE: [ROLE_PM, ROLE_ADMIN, "System Manager", *ERPNEXT_DUTY_ROLES[DUTY_DECIDE]],
	DUTY_REVIEW: [ROLE_REVIEWER, *ERPNEXT_DUTY_ROLES[DUTY_REVIEW]],
	DUTY_QUALITY: [ROLE_QUALITY, *ERPNEXT_DUTY_ROLES[DUTY_QUALITY]],
	DUTY_SAFETY: [ROLE_SAFETY, *ERPNEXT_DUTY_ROLES[DUTY_SAFETY]],
	DUTY_WORK: [ROLE_MEMBER, ROLE_PM, *ERPNEXT_DUTY_ROLES[DUTY_WORK]],
	DUTY_REPORTS: [ROLE_VIEWER, ROLE_PM, ROLE_QUALITY_MGR, ROLE_SAFETY_MGR, *ERPNEXT_DUTY_ROLES[DUTY_REPORTS]],
	DUTY_MANAGE_QUALITY: [ROLE_QUALITY_MGR, ROLE_ADMIN, "System Manager", *ERPNEXT_DUTY_ROLES[DUTY_MANAGE_QUALITY]],
	DUTY_MANAGE_SAFETY: [ROLE_SAFETY_MGR, ROLE_ADMIN, "System Manager", *ERPNEXT_DUTY_ROLES[DUTY_MANAGE_SAFETY]],
	DUTY_ASSIGN: [ROLE_PM, ROLE_ADMIN, *ERPNEXT_DUTY_ROLES[DUTY_ASSIGN]],
	DUTY_HANDOVER: [ROLE_PM, *ERPNEXT_DUTY_ROLES[DUTY_HANDOVER]],
}

# Which manager duty runs each kind of check.
MANAGE_CHECK_DUTY = {"Quality": DUTY_MANAGE_QUALITY, "Safety": DUTY_MANAGE_SAFETY}

# The six Anant stages every workflow maps onto.
STAGE_NOT_STARTED = "Not started"
STAGE_IN_PROGRESS = "In progress"
STAGE_IN_REVIEW = "In review"
STAGE_CHANGES = "Changes needed"
STAGE_DONE = "Done"
STAGE_CANCELLED = "Cancelled"
STAGES = (STAGE_NOT_STARTED, STAGE_IN_PROGRESS, STAGE_IN_REVIEW, STAGE_CHANGES, STAGE_DONE, STAGE_CANCELLED)
CLOSED_STAGES = (STAGE_DONE, STAGE_CANCELLED)

# Used when a task has no workflow, or its state is not mapped yet.
TASK_STATUS_STAGE = {
	"Open": STAGE_NOT_STARTED,
	"Template": STAGE_NOT_STARTED,
	"Working": STAGE_IN_PROGRESS,
	"Overdue": STAGE_IN_PROGRESS,
	"Pending Review": STAGE_IN_REVIEW,
	"Completed": STAGE_DONE,
	"Cancelled": STAGE_CANCELLED,
}

# Task status Anant sets when a task moves to a stage and no workflow is active.
STAGE_TASK_STATUS = {
	STAGE_NOT_STARTED: "Open",
	STAGE_IN_PROGRESS: "Working",
	STAGE_IN_REVIEW: "Pending Review",
	STAGE_CHANGES: "Working",
	STAGE_DONE: "Completed",
	STAGE_CANCELLED: "Cancelled",
}

# Feature switches in Anant Settings, with the screen wording.
FEATURES = {
	"enable_reviews": "Reviews",
	"enable_quality_checks": "Quality inspections",
	"enable_safety_checks": "Safety inspections",
	"enable_extensions": "Deadline extensions",
	"enable_handover": "Hand over and leave a task",
	"enable_collaboration": "Collaboration",
}

CHECK_DOCTYPES = {"Quality": "Anant Quality Inspection", "Safety": "Anant Safety Inspection"}
# Inspection statuses, in one place (audit F-22)
OPEN_CHECK_STATUSES = ("Planned", "Open", "Failed", "Postponed")
CLOSED_CHECK_STATUSES = ("Passed", "Re-inspected", "Cancelled", "Waived")  # nothing more to do
RESULT_CHECK_STATUSES = ("Passed", "Failed", "Re-inspected", "Waived")  # has a result (or a waiver)

# Desk pages and the duties that open them. Page roles are synced from this on install and
# whenever the Duties table changes, so custom roles get the right screens.
PAGE_DUTIES = {
	"anant": DUTIES,
	"anant-my-work": (DUTY_WORK,),
	"anant-team-board": (DUTY_DECIDE,),
	"anant-approvals": (DUTY_DECIDE,),
	"anant-review-queue": (DUTY_REVIEW, DUTY_DECIDE),
	"anant-quality-inspections": (DUTY_QUALITY, DUTY_MANAGE_QUALITY, DUTY_DECIDE),
	"anant-safety-inspections": (DUTY_SAFETY, DUTY_MANAGE_SAFETY, DUTY_DECIDE),
	"anant-reports": (DUTY_REPORTS, DUTY_DECIDE, DUTY_MANAGE_QUALITY, DUTY_MANAGE_SAFETY),
	"anant-setup": (DUTY_SETUP,),
	"anant-setup-wizard": (DUTY_SETUP,),
	"anant-settings": (DUTY_SETUP,),
	"anant-help": DUTIES,
}

# Home screen for each duty, highest first.
HOME_BY_DUTY = (
	(DUTY_SETUP, "anant-setup"),
	(DUTY_DECIDE, "anant-team-board"),
	(DUTY_REVIEW, "anant-review-queue"),
	(DUTY_MANAGE_QUALITY, "anant-quality-inspections"),
	(DUTY_MANAGE_SAFETY, "anant-safety-inspections"),
	(DUTY_QUALITY, "anant-quality-inspections"),
	(DUTY_SAFETY, "anant-safety-inspections"),
	(DUTY_WORK, "anant-my-work"),
	(DUTY_REPORTS, "anant-reports"),
)
