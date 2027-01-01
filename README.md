# Anant

Anant adds task teams, reviews, quality and safety inspections, deadline extensions, task handovers and
collaboration requests to Projects. Tasks stay ordinary tasks, so timesheets, Gantt charts, project
progress and reports keep working.

This is Anant v2, a clean rebuild of v1. It installs everything it needs in one step and depends on
nothing but standard Frappe and its Projects app.

## Requirements

- Frappe Framework 16 with the Projects app, version 16, installed first
- Python 3.14, Node 24 (the Frappe v16 defaults)

## Install

```bash
bench get-app https://github.com/techo0001/anant-v2
bench --site <your-site> install-app anant
bench build --app anant
```

There are no steps after install. Anant is set up in the standard screens: the Task workflow in the
Workflow builder, permissions in Role Permission Manager, inspection templates in Quality Inspection
Template, service levels in Service Level Agreement. **Anant Settings** holds only what is Anant's own:
which workflow is live (Workflows tab), the features, each company's settings, and links to the
standard screens (Connections tab).

`bench migrate` re-runs the same setup steps, so updates need no manual work either.

## What install creates

| What | Where it comes from |
| --- | --- |
| 16 Anant doctypes | `anant/anant/doctype/` (standard doctype files, nothing kept only in the database) |
| 9 Permission Types: "decide" and "review" on Anant Review Round, "inspect" and "manage" on the inspections, "work" and "assign_users" on Task, "nominate" on Anant Handover | `anant/anant/permission_type/` (synced like doctypes) |
| 9 roles and 9 role profiles (made only when missing, so your edits survive `bench migrate`) | `anant/install.py` (`ensure_roles`, `ensure_role_profiles`) |
| Task fields: `anant_stage`, `anant_team` (the **Users** tab), `anant_checks_required`, `anant_review_round`, `anant_review_via`, `anant_rework_count` and the Amendment Remarks field, plus tabs and a panel | `anant/install.py` (`create_custom_fields`) |
| 3 fields on Quality Action (`anant_task`, `anant_check_doctype`, `anant_check`) and `anant_skip_early_review` on Project | `anant/install.py` |
| Fields on Quality Inspection Template (Anant inspection type, rules), its parameter rows (answer, unit, must pass) and Quality Inspection Reading (not applicable, how serious, photo, remarks) | `anant/install.py` (`create_custom_fields`) |
| Create and write on Quality Action, Quality Inspection Template and Quality Inspection Parameter for the inspection roles; select and read on Project for every role that has an Anant permission | Custom DocPerm rows, visible in Role Permission Manager |
| A Service Level Agreement for each kind of pending record, a Notification for each that tells managers when its SLA is breached, and two task reminder Notifications (switched off) | `anant/services/sla.py`, on a new site only |
| The "Anant Deadline Extension Approval" workflow (one step: the roles that decide) | `anant/services/extension_flow.py`, on a new site only |
| Two indexes on the Anant Activity log | `anant/install.py` (`add_indexes`) |
| 3 standard Task workflow templates (Simple, With Review, With Review and Inspections), all inactive, with a Status Category on each state | `anant/install.py`, created only if missing |
| Every feature (reviews, inspections, extensions, handover and exit, collaboration) switched on in Anant Settings; switch them off there | `anant/install.py` (`setup_settings`) |
| "work" and "assign_users" on Task for the default roles (the other permissions come in the doctype files) | `anant/install.py` (`setup_default_access`), on a new site only |
| "Anant Stages" Kanban board on Task (standard Kanban, one column per stage) | `anant/anant/doctype/task/kanban_board/` |
| Workspace, sidebar and 9 desk pages | `anant/anant/workspace/`, `anant/anant/sidebar/`, `anant/anant/page/` |

Uninstall removes the fields Anant added, the Custom DocPerm rows Anant added (it keeps a list, so
rows your site made itself are left alone), Anant's Permission Types, unused Anant role profiles
and the Service Level Agreements, Notifications and request workflow it made. Where Anant's install made Frappe copy the standard Project or Quality Action
permission rows into Custom DocPerm, and nobody changed them since, uninstall gives those doctypes
their standard rows back.

## What `bench migrate` changes

`after_migrate` runs the same steps as install (`anant/install.py`, `setup`). Each one only adds
what is missing, except the two marked *reverts*:

| Step | What it does on an existing site |
| --- | --- |
| `create_custom_fields`, `setup_amendment_remarks` | Adds Anant's Task, Project, Quality Action and Workflow fields that are missing |
| `ensure_roles`, `ensure_role_profiles` | Creates Anant's roles and role profiles only if missing (your edits stay) |
| `setup_settings` | Switches the features, email notifications and Techo Solar sync on only on a new site |
| `ensure_notification_type` | Creates the "Anant" Notification Type if missing (Anant's notifications are emailed through it) |
| `setup_quality_action_permissions`, `setup_template_permissions`, `setup_site_role_permissions`, `setup_project_access` | Adds Custom DocPerm rows that are missing; never for Guest, All, Desk User or roles without desk access |
| `lock_service_doctypes` | *Reverts*: write, create and delete on Anant's service records (inspections, requests, review rounds) go back to administrators only. Each row it changes is listed in the Error Log |
| `setup_workflow_templates`, `mark_workflow_templates`, `set_template_meanings` | Creates the standard workflow templates if missing, inactive; gives inactive ones without status categories their suggested ones |
| `add_indexes` | Adds missing indexes |
| `adopt_workflow` | Never switches or copies the live workflow. Gives it suggested status categories only when none of its states has one; the Workflows tab of Anant Settings lists it as needing review when a state has no category or a step cannot run on the site |
| Bringing in existing tasks | A background job, queued only when tasks lack a stage, a team or their shares |

Migrate never gives Anant permissions, and neither does anything else in Anant: they are given in
Role Permission Manager. Service levels, notifications and the request approval workflow are made once (on install,
or by the patch that brought them in); after that they are yours to change.

## Connected apps (Techo Solar, Techo RCC, Techo EPS)

Every Techo app follows the same convention, so any of them can be used alone or together, installed
in any order:

- **No app imports another.** Each has a `connected_apps` module (Anant's is
  `anant/services/connected_apps.py`); the others look its functions up by name and carry on
  without them.
- **A switch for each app, on by default.** Anant Settings > Connected apps has *Sync tasks with
  Techo Solar*, *Sync with Techo RCC* and *Sync with Techo EPS*, on for a new site (company rule)
  and switched on for existing sites by a patch. A link runs only while both apps allow it (each app
  has its own switch for Anant), and never while the other app is not installed. The status table
  under the switches shows which links are in sync.
- **Installed later, caught up.** Frappe tells every app when another is installed
  (`after_app_install`); each app then catches up the data it owns, in a background job. A link
  switched back on catches up too. **Sync now** in Anant Settings runs both sides again.
- **Catch-ups are safe and told.** One catch-up of a link runs at a time (a file lock in the app
  that writes, and one queued job per kind), a second run only fills what is missing, and the app
  that made something records it and tells the System Managers. The status table shows the last
  catch-up of each link. A write another app asks Anant for lands whole or not at all.

**Alerts from all three** (`receive_exception_card`): a price above the limit, a returned drawing, a
snag or a perk to approve becomes one open ToDo for each record and kind of alert. The same alert
again changes nothing, other words are added to that ToDo. The people with the roles the app names,
who have access to the project and company, are notified. An alert about a task never puts anyone on
its team. With the link off the ToDo is still made, without a notification or an Activity log line.

**Techo Solar** makes and moves tasks for its field records (`save_task`):
- a new task is owned by the user Techo Solar names, else whoever made the record, else the user
  Techo Solar acts as;
- with a Task workflow active, Techo Solar never moves it. Its approval steps go to the Activity log
  ("Connected app"). With no workflow, the stage moves only when Anant's checks allow it; a refused
  move keeps the stage, saves the other values and says why in the Activity log;
- it may write Task fields such as subject, project, dates and its own `techo_*` fields; never Anant's
  fields, the status, the workflow state, the team, templates or dependencies;
- tasks that come from the Techo EPC field app are saved with `save_field_task`, with the sync switch on or
  off: only for a user with the role Solar Integration and a task with `custom_tracker_ref` set, which Techo
  Solar confirms (`is_field_sync`). The Task status, stage and workflow step move together. An open review,
  inspection, stop-work order or unfinished dependency still stops the move and the app gets the reason;
- the Task form shows a Stop Work Order in force, an approved or active grid shutdown, and open
  condition (CBM) alerts at the task's plant site, read with the person's own permissions.

**Techo RCC** (Resource Control Centre):
- when a Final Planning is submitted, the employees it confirms for each task join that task's team
  (`add_planned_people`): as contributors with no share, or as Task Owner when the task has none.
  They show as joined via *Planned*, the Activity log says so, and a finished task is left alone;
- open RCC Issues that list a task under Affected Tasks show on its Task form;
- RCC's staffing screens read Anant's workload (open tasks per person, however they joined:
  `open_tasks_by_user`) and each task's stage, Task Owner and lateness (`task_summary`).

**Techo EPS**:
- EPS builds a ready-made Share component, *Anant task team*, from `eps_presets`: it splits a task's
  points by the team's shares of work. An EPS administrator adds it to a structure;
- EPS asks Anant who earns from a task (`team_members`) so nobody approves work they earn from;
- when a task is done Anant stamps *Approved first time*, *Days late when done* and *Inspections
  passed first time* on it (`services/quality_marks.py`), so EPS rules can give bonuses or
  deductions for them. They are worked out by Anant and cannot be set by hand;
- the Task form shows the task's EPS points, and My Work shows *Points This Month*.

## How it fits the standard Projects app

- **Task stays the record of the work.** Anant reacts to Task through document events registered in
  one place (`anant/events/task.py`). It never overrides standard classes, forms or whitelisted methods.
  Two things wrap Frappe at runtime, both narrowly: while a delegate acts for someone who is away,
  `frappe.get_roles` adds that person's workflow roles for that one request only
  (`services/access.py`, `acting_roles`); and the Task form narrows the workflow buttons it shows
  to the steps Anant allows (`public/js/task.js`).
- **Workflows are workflows.** Build a Task workflow in the Workflow builder and give each state
  its **Status Category** there (To Do, Working, Review, Final Decision, Inspections, Amendment
  Required, Done, Cancelled), with an optional Review Level Name and "Notify Managers"; on each step,
  "Reason Required". Anant keeps no copy: it reads the workflow itself, so an edit in the builder
  counts at once. One workflow means the same for every company; use step conditions (for example
  `doc.company == "..."`) for company paths. Anant only switches a workflow on after you confirm;
  `bench migrate` never switches or copies one. **Anant Settings > Workflows** shows each state's
  category and roles, states with no category and steps that cannot run on the site, and switches
  the live workflow (asking where open tasks in states the new one lacks should go).
- **Permissions are role permissions.** Role Permissions decide what each role may do, User
  Permissions on Company and Project decide which records people see. People who decide, set Anant
  up or view reports see every Anant record (review rounds, inspections, requests, the activity
  log) in Desk lists and the REST API, across the whole site; give them a User Permission on Company
  to keep them to their own companies (every Anant record carries its company). Task team members get the task
  shared with them. Reviewers, inspectors and invitees outside the team get read access only while
  they need it: it is taken back when the review ends, the inspection closes or the invitation is
  declined (recorded in **Anant Task Share**). A share given by hand is never taken back.
- **Separation of duties.** Nobody reviews, inspects or approves a task, or a request on it, while
  they are on it or after they exit it, and nobody acts at two review levels of one round, whether
  from Anant's screens or the standard workflow buttons.
- **Deleting a task keeps its activity log**, with a last line saying who deleted it.
- **Permissions, not role names.** What people may do in Anant is a permission on a doctype (for
  example "decide" on Anant Review Round, "inspect" on Anant Quality Inspection), given to roles
  in Role Permission Manager. Your own roles (Site Head, Junior Engineer) work without code
  changes. Every Anant screen opens for desk users and shows what their permissions allow. A role
  that takes a review step in the live workflow (a Director, a Client) sees the Review Queue
  without any Anant permission: the workflow is what lets it act. Guest, All, Desk User and roles
  without desk access never count.
- **Inspections use the standard quality records.** Templates are Quality Inspection Templates
  marked Quality or Safety for Anant, with standard parameters and acceptance criteria; readings
  are Quality Inspection Reading rows judged by the standard acceptance code; corrective actions
  are Quality Actions. Only the inspection record itself is Anant's, because the stock Quality
  Inspection needs an item and cannot point at a Task.
- **Quality Assurance Plans (QAP).** A Quality Plan holds the inspection points agreed with a
  vendor or customer, typed in or imported from .xlsx or .csv. It is submitted, approved or returned,
  and revised. Approval turns it into Quality Inspection Templates, which are planned only on tasks of
  the plan's own company, project (or project type) and stage, and retires the templates of earlier
  revisions. Hold and Witness points need the sign-off of each party named before an inspection can
  pass. Status, approver and revision are set only by these actions. Quality Plans are in the site's
  Quality menu, not Anant's (next point).
- **One Quality and Safety menu.** On install (or once, by a patch) `services/quality_menu.py` names
  ERPNext's Quality menu "Quality and Safety", adds Quality Plan to it and takes out the site's own Safety
  Goal, Safety Procedure and Safety Feedback, whose records are kept. It is saved as the site's arrangement
  (Custom Sidebar and Dock), so ERPNext is not changed and you can edit it from the desk afterwards.
- **Service levels are Service Level Agreements.** How long reviews, requests and inspections may
  stay pending, on which days and hours, is set in each Service Level Agreement; the standard hourly
  job marks breached ones and a Notification tells the managers.
- **Request approvals are a workflow.** Who approves a deadline extension, in how many steps,
  is the "Anant Deadline Extension Approval" workflow; add steps or company conditions in the
  Workflow builder.
- **No workflow needed to start.** With no active Task workflow, stages follow the Task status
  (Open, Working, Pending Review, Completed, Cancelled). Anant reads the state field each workflow
  names for itself, so it never assumes a `workflow_state` column exists.
- **Existing tasks come in automatically.** After install, after `bench migrate`
  and whenever a workflow with status categories goes live, a background job gives older tasks their stage and builds
  their task team from Assigned To (first person owns the task). If no background worker is
  running at the time, the next `bench migrate` queues it again.
- **The stage board is the standard Kanban.** Dragging a card sets the Stage; Anant turns that into
  the Task status (no workflow) or a workflow step the user is allowed to take, and refuses the move
  otherwise, with the same review and inspection rules as every other move.
- **No site names in code.** Features switch on and off in Anant Settings.

## Moving from Anant v1

The v1 import runs from the command line (it is not on any screen). It reads the v1 tables
directly, so it works after the v1 code is gone. Run a dry run first: it writes nothing and shows
what would come in, what is skipped and what needs a look.

| v1 | v2 |
| --- | --- |
| Task users (Task Owner, Co-Owner) | Task users (Owner, Contributor) |
| Safety inspection templates, quality inspection templates in use | Quality Inspection Templates marked Safety or Quality for Anant (the quality ones are the same templates) |
| Task review rounds | Review rounds |
| Task quality and safety inspections (a current Safety Hold keeps work stopped) | Quality and safety inspections |
| EPS timeline extensions (not drafts) | Deadline extensions |
| Task exit requests | Task exit requests |
| Task collaboration requests | Collaboration requests |
| Task events and exit events | Activity log |

Open v1 items arrive open, and finished ones arrive with their final result as history. v1 records
are never changed. Each imported record is noted in **Anant Import Record**, so running the import
again only adds what is new.

```bash
bench --site <site> execute anant.legacy.v1_import.run --kwargs "{'dry_run': 1}"
bench --site <site> execute anant.legacy.v1_import.run
# once the result is checked: remove write, create and delete from the v1 doctypes
bench --site <site> execute anant.legacy.v1_import.lock_v1_records
```

## Screens

| Screen | Who sees it (by permission) |
| --- | --- |
| My Work | Work on tasks |
| Team Board, Approvals | Decide on reviews and approve requests |
| Stage board (Kanban on Task) | Everyone who can see tasks |
| Review Queue | Review submitted work, Decide |
| Quality Inspections | Carry out quality inspections, Manage quality inspections, Decide |
| Safety Inspections | Carry out safety inspections, Manage safety inspections, Decide |
| Reports: Task Delivery, Project Summary, Inspection Results, Time in State (standard Script Reports) | View reports (report on Anant Activity) |
| Anant Settings (Workflows, Features, Companies, Connections) | Set up Anant (write on Anant Settings) |

The Task form gains a stage track, a **Task** menu (Request Collaboration, Deadline Extension, Exit
Task, Task Handover), a primary button for the next workflow step, and **Users** and
**Reviews and Inspections** tabs. Every screen opens tasks in a side drawer.

Every list screen is laid out the same way, from the shared parts in `public/js/anant/ui.js`: a strip of
figures (click one to filter the list), the main card with tabs and a search (`anant.ui.panel`), one table
(`anant.ui.table`) and, where there is one, a side column of short lists (`anant.ui.side`). A row shows one
button, its next step; the other actions are in its "..." menu (`anant.ui.row_actions`). Build new
screens from these parts.

**Wording.** Labels and buttons are in Title Case, messages in sentences, with one term for each thing:
Task Handover, Exit Task, Deadline Extension, Collaboration, Overdue, Pending, Returned for Amendment,
Delegate, Stop Work Order, Corrective Measures. Statuses and options kept in records (for example
"Leave this task" or "Sent back") keep their stored values, which other apps, workflows and old
records rely on; `anant/translations/en.csv` gives the words people see for them.

Also in this version:

- **Review levels.** A Task workflow with several review states (for example Tech Lead review, then
  Team Lead approval) becomes a review chain: earlier levels recommend, the final level decides.
  A project can skip earlier levels ("Final approver only").
- **Notifications by email.** Anant's notifications show in the bell and, with *Email notifications*
  on in Anant Settings, also go by email through Anant's own Notification Type. Each person can
  untick Anant under Email notifications in their own Notification Settings. Needs an outgoing
  email account.
- **Out of office.** Reviewers, approvers, inspectors and managers name a delegate for a date
  range (optionally one company), up to the limit in Anant Settings (30 days by default). The
  delegate must be an active desk user who can see the company. The delegate acts with the absent
  person's workflow roles, and the log says so. Setting Anant up is never delegated.
- **Blind audit.** With "hide inspector from team" on, the task's people cannot find the inspector
  through the inspection's Assigned To, its "last changed by", version history or the activity log.
- **Service levels.** A Service Level Agreement per kind of pending record (add one per company
  with a condition for different hours); breached items show red on every screen and a Notification
  tells the managers once. Task reminders (due today, overdue) are Notifications too; Anant Settings >
  Features > Task Reminders switches them on and off (it is the Notification's own Enabled).
- **Approving together.** On Approvals, tick several requests and approve them as they were asked for. A
  request that needs a new Task Owner, exceeds a rule limit, goes to a higher approver or has an open exit
  checklist item has no box and is decided on its own.
- **Comments and files in the drawer.** The drawer uses the standard comment editor and upload. Typing @
  offers only users who can open the task, and they are notified.
- **Gantt and Calendar.** The menus of Team Board and My Work open the standard Task views, for the project
  picked on the Team Board.
- **Inspections.** Postpone, waive (never an inspection that stopped work), certificates (PDF), photos,
  re-inspections and corrective actions (Quality Action). Sign-offs by Own Team, Customer, TPI and Vendor
  on the points a QAP marks Hold or Witness.

## Code layout

```
anant/
  constants.py        roles, permissions, stages, pages
  install.py          install, migrate and uninstall steps
  events/task.py      the single Task event dispatcher
  services/           business rules: access, team, workflows, reviews, checks (inspections),
                      templates, requests, extension_flow, sla, activity
  services/stage_map.py   the read model (live workflow, task state, map row, stage); imports no other service
  services/kanban.py      the "Anant Stages" board
  services/connected_apps.py  Techo Solar, Techo RCC and Techo EPS (switches in Anant Settings)
  services/quality_marks.py   how a task went, stamped when it is done (for EPS rules)
  legacy/             the one-time Anant v1 import (not loaded in normal use)
  api/                whitelisted endpoints for the screens (each checks access first)
  anant/doctype/      the 16 doctypes
  anant/page/         desk pages
  anant/report/       the Script Reports (their figures come from api/home.py, reports)
  public/js/          shared UI, dialogs, Task form additions (anant.bundle.js on every Desk page;
                      the anant_inspections bundle loads only on the inspection pages)
  tests/              end-to-end tests
```

## Tests

```bash
bench --site <test-site> set-config allow_tests true
bench --site <test-site> run-tests --app anant
```

The tests cover install, permissions and custom roles, task teams and sharing, stage mapping, the review
round flow, quality inspections with corrective actions and re-inspections, stop work, deadline extensions,
task handovers, task exits and collaboration requests.

Run them on a throwaway site only: they switch the site's active Task workflow and some commit.
GitHub Actions runs them on a fresh version-16 site, with the Projects app, for every pull request and push
to `main` (`.github/workflows/ci.yml`), together with `ruff check`.

## Not in this version

- Points of Anant's own: points come from Techo EPS when it is installed (see Connected apps).

## License

MIT
