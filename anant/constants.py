"""Names Anant uses everywhere. Code checks permissions, never role names (see services/access.py)."""

# Built-in roles. They are only the starting set: any role can get Anant permissions in Role Permission Manager.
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
# Site roles that get the quality and safety manager permissions when the site has them.
ERP_QUALITY_MGR = "Quality Manager"
ERP_SAFETY_MGR = "Safety Manager"

# What people may do in Anant. Each one is a permission on a doctype, given to roles in Role
# Permission Manager like any other permission ("decide", "review", "inspect", "manage",
# "assign_users", "nominate" and "work" are Permission Types that Anant ships). Code checks these
# keys with access.has_access, never role names.
CAN_SETUP = "setup"
CAN_DECIDE = "decide"
CAN_REVIEW = "review"
CAN_QUALITY = "inspect_quality"
CAN_SAFETY = "inspect_safety"
CAN_WORK = "work"
CAN_REPORTS = "reports"
CAN_MANAGE_QUALITY = "manage_quality"
CAN_MANAGE_SAFETY = "manage_safety"
CAN_ASSIGN = "assign"
CAN_HANDOVER = "handover"
ACCESS_KEYS = (
	CAN_SETUP,
	CAN_DECIDE,
	CAN_REVIEW,
	CAN_QUALITY,
	CAN_SAFETY,
	CAN_WORK,
	CAN_REPORTS,
	CAN_MANAGE_QUALITY,
	CAN_MANAGE_SAFETY,
	CAN_ASSIGN,
	CAN_HANDOVER,
)

# key -> (doctype, permission type)
ACCESS_RULES = {
	CAN_SETUP: ("Anant Settings", "write"),
	CAN_DECIDE: ("Anant Review Round", "decide"),
	CAN_REVIEW: ("Anant Review Round", "review"),
	CAN_QUALITY: ("Anant Quality Inspection", "inspect"),
	CAN_SAFETY: ("Anant Safety Inspection", "inspect"),
	CAN_WORK: ("Task", "work"),
	CAN_REPORTS: ("Anant Activity", "report"),
	CAN_MANAGE_QUALITY: ("Anant Quality Inspection", "manage"),
	CAN_MANAGE_SAFETY: ("Anant Safety Inspection", "manage"),
	CAN_ASSIGN: ("Task", "assign_users"),
	CAN_HANDOVER: ("Anant Handover", "nominate"),
}

# What each key means, in the words screens and messages use.
ACCESS_LABELS = {
	CAN_SETUP: "Configure Anant",
	CAN_DECIDE: "Decide reviews and approve requests",
	CAN_REVIEW: "Review submitted work",
	CAN_QUALITY: "Conduct quality inspections",
	CAN_SAFETY: "Conduct safety inspections",
	CAN_WORK: "Execute tasks",
	CAN_REPORTS: "View reports",
	CAN_MANAGE_QUALITY: "Manage quality inspections",
	CAN_MANAGE_SAFETY: "Manage safety inspections",
	CAN_ASSIGN: "Assign users to tasks",
	CAN_HANDOVER: "Initiate task handover",
}

# The project roles that come with the Projects module get Anant permissions too, so people who
# already use Projects can use Anant straight after install. Change it in Role Permission Manager.
STANDARD_ACCESS_ROLES = {
	CAN_DECIDE: ["Projects Manager"],
	CAN_REVIEW: ["Projects Manager"],
	CAN_QUALITY: [ERP_QUALITY_MGR],
	CAN_SAFETY: [ERP_SAFETY_MGR],
	CAN_WORK: ["Projects User", "Projects Manager"],
	CAN_REPORTS: ["Projects Manager", ERP_QUALITY_MGR, ERP_SAFETY_MGR],
	CAN_MANAGE_QUALITY: [ERP_QUALITY_MGR],
	CAN_MANAGE_SAFETY: [ERP_SAFETY_MGR],
	CAN_ASSIGN: ["Projects Manager"],
	CAN_HANDOVER: ["Projects Manager"],
}

# Who gets each permission on a new site (the doctype files and install.py carry these).
DEFAULT_ACCESS_ROLES = {
	CAN_SETUP: [ROLE_ADMIN, "System Manager"],
	# administrators approve requests and decide reviews too (they run the site)
	CAN_DECIDE: [ROLE_PM, ROLE_ADMIN, "System Manager", *STANDARD_ACCESS_ROLES[CAN_DECIDE]],
	CAN_REVIEW: [ROLE_REVIEWER, *STANDARD_ACCESS_ROLES[CAN_REVIEW]],
	CAN_QUALITY: [ROLE_QUALITY, *STANDARD_ACCESS_ROLES[CAN_QUALITY]],
	CAN_SAFETY: [ROLE_SAFETY, *STANDARD_ACCESS_ROLES[CAN_SAFETY]],
	CAN_WORK: [ROLE_MEMBER, ROLE_PM, *STANDARD_ACCESS_ROLES[CAN_WORK]],
	CAN_REPORTS: [ROLE_VIEWER, ROLE_PM, ROLE_QUALITY_MGR, ROLE_SAFETY_MGR, *STANDARD_ACCESS_ROLES[CAN_REPORTS]],
	CAN_MANAGE_QUALITY: [ROLE_QUALITY_MGR, ROLE_ADMIN, "System Manager", *STANDARD_ACCESS_ROLES[CAN_MANAGE_QUALITY]],
	CAN_MANAGE_SAFETY: [ROLE_SAFETY_MGR, ROLE_ADMIN, "System Manager", *STANDARD_ACCESS_ROLES[CAN_MANAGE_SAFETY]],
	CAN_ASSIGN: [ROLE_PM, ROLE_ADMIN, *STANDARD_ACCESS_ROLES[CAN_ASSIGN]],
	CAN_HANDOVER: [ROLE_PM, *STANDARD_ACCESS_ROLES[CAN_HANDOVER]],
}

# Which manager permission runs each kind of check.
MANAGE_CHECK = {"Quality": CAN_MANAGE_QUALITY, "Safety": CAN_MANAGE_SAFETY}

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
	"enable_quality_checks": "Quality Inspections",
	"enable_safety_checks": "Safety Inspections",
	"enable_extensions": "Deadline Extensions",
	"enable_handover": "Task Handover and Exit",
	"enable_collaboration": "Collaboration",
}

CHECK_DOCTYPES = {"Quality": "Anant Quality Inspection", "Safety": "Anant Safety Inspection"}
# Inspection statuses, in one place (audit F-22)
OPEN_CHECK_STATUSES = ("Planned", "Open", "Failed", "Postponed")
CLOSED_CHECK_STATUSES = ("Passed", "Re-inspected", "Cancelled", "Waived")  # nothing more to do
RESULT_CHECK_STATUSES = ("Passed", "Failed", "Re-inspected", "Waived")  # has a result (or a waiver)

# Home screen for each permission, highest first.
HOME_BY_ACCESS = (
	(CAN_DECIDE, "anant-team-board"),
	(CAN_REVIEW, "anant-review-queue"),
	(CAN_MANAGE_QUALITY, "anant-quality-inspections"),
	(CAN_MANAGE_SAFETY, "anant-safety-inspections"),
	(CAN_QUALITY, "anant-quality-inspections"),
	(CAN_SAFETY, "anant-safety-inspections"),
	(CAN_WORK, "anant-my-work"),
	(CAN_REPORTS, "query-report/Anant Task Delivery"),
	(CAN_SETUP, "anant-settings"),  # only someone who does nothing but set Anant up starts there
)
