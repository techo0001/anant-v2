# Anant

Anant adds task teams, reviews, quality and safety inspections, deadline extensions, hand overs and help
requests to ERPNext Projects. Tasks stay ERPNext tasks, so timesheets, Gantt charts, project
progress and reports keep working.

This is Anant v2, a clean rebuild of v1. It installs everything it needs in one step and depends on
nothing but standard Frappe and ERPNext.

## Requirements

- Frappe Framework 16 and ERPNext 16
- Python 3.14, Node 24 (the Frappe v16 defaults)

## Install

```bash
bench get-app https://github.com/techo0001/anant-v2
bench --site <your-site> install-app anant
bench build --app anant
```

There are no steps after install. The first time an Anant administrator (or a System Manager) opens
**Anant** from the apps screen, the Setup Wizard starts.

`bench migrate` re-runs the same setup steps, so updates need no manual work either.

## What install creates

| What | Where it comes from |
| --- | --- |
| 24 Anant doctypes | `anant/anant/doctype/` (standard doctype files, nothing kept only in the database) |
| 9 roles and 9 role profiles (made only when missing, so your edits survive `bench migrate`) | `anant/install.py` (`ensure_roles`, `ensure_role_profiles`) |
| Task fields: `anant_stage`, `anant_team` (the **Users** tab), `anant_checks_required`, `anant_review_round`, `anant_review_via`, `anant_rework_count` and the Amendment Remarks field, plus tabs and a panel | `anant/install.py` (`create_custom_fields`) |
| 3 fields on Quality Action (`anant_task`, `anant_check_doctype`, `anant_check`) and `anant_skip_early_review` on Project | `anant/install.py` |
| Create and write on Quality Action for the inspection roles; select and read on Project for every role that holds a duty | Custom DocPerm rows, visible in Role Permission Manager |
| Two indexes on the Anant Activity log for the service level job and the morning summary | `anant/install.py` (`add_indexes`) |
| 3 ready-made Task workflows (Simple, With Review, With Review and Inspections), all inactive | `anant/install.py`, created only if missing |
| Default duties table in Anant Settings, with every feature (reviews, inspections, extensions, hand over, collaboration) switched on; switch them off in Anant Settings | `anant/install.py` (`setup_settings`) |
| "Anant Stages" Kanban board on Task (standard ERPNext Kanban, one column per stage) | `anant/anant/doctype/task/kanban_board/` |
| Workspace, sidebar and 10 desk pages | `anant/anant/workspace/`, `anant/anant/sidebar/`, `anant/anant/page/` |

Uninstall removes the Task, Project and Quality Action fields, the Custom DocPerm rows Anant added
(it keeps a list, so rows your site made itself are left alone), unused Anant role profiles and the
workflow maps. Where Anant's install made Frappe copy the standard Project or Quality Action
permission rows into Custom DocPerm, and nobody changed them since, uninstall gives those doctypes
their standard rows back.

## What `bench migrate` changes

`after_migrate` runs the same steps as install (`anant/install.py`, `setup`). Each one only adds
what is missing, except the two marked *reverts*:

| Step | What it does on an existing site |
| --- | --- |
| `create_custom_fields`, `setup_amendment_remarks` | Adds Anant's Task, Project, Quality Action and Workflow fields that are missing |
| `ensure_roles`, `ensure_role_profiles` | Creates Anant's roles and role profiles only if missing (your edits stay) |
| `setup_settings` | Fills the Duties table only when it is empty (a new site) |
| `setup_quality_action_permissions`, `setup_site_role_permissions`, `setup_project_access` | Adds Custom DocPerm rows that are missing; never for Guest, All, Desk User or roles without desk access |
| `lock_service_doctypes` | *Reverts*: write, create and delete on Anant's service records (inspections, requests, review rounds) go back to administrators only. Each row it changes is listed in the Error Log |
| `setup_workflow_templates`, `mark_workflow_templates` | Creates the ready-made workflows if missing, inactive |
| `sync_page_roles` | *Reverts*: each Anant page's roles are rewritten from the Duties table |
| `add_indexes` | Adds missing indexes |
| `adopt_workflow` | Never switches or copies the live workflow. Maps it with suggested stages only when it has no map; marks it "Needs review" when it has steps that cannot run on the site |
| `meanings_onto_workflows` | Copies state meanings onto workflows that have none yet |
| Bringing in existing tasks | A background job, queued only when tasks lack a stage, a team or their shares |

Migrate never gives duties: a workflow map only proposes them, and Anant Setup asks first.

## How it fits ERPNext

- **Task stays the record of the work.** Anant reacts to Task through document events registered in
  one place (`anant/events/task.py`). It never overrides ERPNext classes, forms or whitelisted methods.
  Two things wrap Frappe at runtime, both narrowly: while a delegate acts for someone who is away,
  `frappe.get_roles` adds that person's workflow roles for that one request only
  (`services/duties.py`, `acting_roles`); and the Task form narrows the workflow buttons it shows
  to the steps Anant allows (`public/js/task.js`).
- **Workflows are ERPNext workflows.** Build a Task workflow in ERPNext's Workflow screen, then map
  each state to one of Anant's six stages in **Anant Setup > Workflows** (Not started, In progress, In
  review, Changes needed, Done, Cancelled). Anant only switches a workflow on after you confirm;
  `bench migrate` never switches or copies one. If someone edits the workflow later, or it has
  steps whose conditions cannot run on the site, its map is marked "Needs review".
- **Permissions are ERPNext permissions.** Role Permissions decide what each role may do, User
  Permissions on Company and Project decide which records people see. Task team members get the task
  shared with them. Reviewers, inspectors and invitees outside the team get read access only while
  they need it: it is taken back when the review ends, the inspection closes or the invitation is
  declined (recorded in **Anant Task Share**). A share given by hand is never taken back.
- **Separation of duties.** Nobody reviews, inspects or approves a task, or a request on it, while
  they are on it or after they leave it, and nobody acts at two review levels of one round, whether
  from Anant's screens or ERPNext's own workflow buttons.
- **Deleting a task keeps its activity log**, with a last line saying who deleted it.
- **Duties, not role names.** Code checks duties (for example "Decide on reviews and approve
  requests"). Anant Settings maps duties to roles, so your own roles (Site Head, Junior Engineer)
  work without code changes. Screens follow duties too. Saving a workflow map only proposes the
  duties its review roles need; nothing is given until you agree. Guest, All, Desk User and roles
  without desk access can never hold a duty.
- **Quality Action is reused** for corrective actions from failed quality and safety inspections.
  ERPNext's stock Quality Inspection is not used, because it cannot point at a Task.
- **No workflow needed to start.** With no active Task workflow, stages follow ERPNext's Task status
  (Open, Working, Pending Review, Completed, Cancelled). Anant reads the state field each workflow
  names for itself, so it never assumes a `workflow_state` column exists.
- **Existing tasks come in automatically.** After install, after `bench migrate`, after the wizard
  and whenever a workflow map goes live, a background job gives older tasks their stage and builds
  their task team from ERPNext's Assigned To (first person owns the task). **Anant Setup > Existing
  tasks** shows what is left and has a button to run it again.
- **The stage board is ERPNext's own Kanban.** Dragging a card sets the Stage; Anant turns that into
  the Task status (no workflow) or a workflow step the user is allowed to take, and refuses the move
  otherwise, with the same review and inspection rules as every other move.
- **No site names in code.** Features switch on and off in Anant Settings.

## Moving from Anant v1

The v1 import runs from the command line (it is not on the Setup screen). It reads the v1 tables
directly, so it works after the v1 code is gone. Run a dry run first: it writes nothing and shows
what would come in, what is skipped and what needs a look.

| v1 | v2 |
| --- | --- |
| Task users (Task Owner, Co-Owner) | Task users (Owner, Contributor) |
| Safety inspection templates, quality inspection templates in use | Inspection templates |
| Task review rounds | Review rounds |
| Task quality and safety inspections (a current Safety Hold keeps work stopped) | Quality and safety inspections |
| EPS timeline extensions (not drafts) | Deadline extensions |
| Task exit requests | Leave this task requests |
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

| Screen | Who sees it (by duty) |
| --- | --- |
| My Work | Work on tasks |
| Team Board, Approvals | Decide on reviews and approve requests |
| Stage board (Kanban on Task) | Everyone who can see tasks |
| Review Queue | Review submitted work, Decide |
| Quality inspections | Carry out quality inspections, Manage quality inspections, Decide |
| Safety inspections | Carry out safety inspections, Manage safety inspections, Decide |
| Reports | View reports, Decide, Manage quality / safety inspections |
| Anant Setup, Setup Wizard | Manage Anant setup |

The Task form gains a stage track, a **Task** menu (Request collaboration, Ask for more time, Hand
over task, Leave this task), a primary button for the next workflow step, and **Users** and
**Reviews and inspections** tabs. Every screen opens tasks in a side drawer.

Also in this version:

- **Review levels.** A Task workflow with several review states (for example Tech Lead review, then
  Team Lead approval) becomes a review chain: earlier levels recommend, the final level decides.
  A project can skip earlier levels ("Final approver only").
- **Out of office.** Reviewers, approvers, inspectors and managers name a delegate for a date
  range (optionally one company), up to the limit in Anant Settings (30 days by default). The
  delegate must be an active desk user who can see the company. The delegate acts with the absent
  person's workflow roles, and the log says so. Setting Anant up is never delegated.
- **Blind audit.** With "hide inspector from team" on, the task's people cannot find the inspector
  through the inspection's Assigned To, its "last changed by", version history or the activity log.
- **Service levels.** Hours per company for reviews, approvals and inspections; an hourly job tells
  managers once about each item over its time, and an optional morning summary.
- **Inspections.** Postpone, waive (never an inspection that stopped work), certificates (PDF), photos,
  re-inspections and corrective actions (ERPNext Quality Action).

## Code layout

```
anant/
  constants.py        roles, duties, stages, pages
  install.py          install, migrate and uninstall steps
  events/task.py      the single Task event dispatcher
  services/           business rules: duties, team, workflows, reviews, checks (inspections), requests, activity
  services/stage_map.py   the read model (live workflow, task state, map row, stage); imports no other service
  services/kanban.py      the "Anant Stages" board
  legacy/             the one-time Anant v1 import (not loaded in normal use)
  api/                whitelisted endpoints for the screens (each checks access first)
  anant/doctype/      the 24 doctypes
  anant/page/         desk pages
  public/js/          shared UI, dialogs, Task form additions (anant.bundle.js on every Desk page;
                      anant_setup and anant_inspections bundles load only on their own pages)
  tests/              end-to-end tests
```

## Tests

```bash
bench --site <test-site> set-config allow_tests true
bench --site <test-site> run-tests --app anant
```

The tests cover install, duties and custom roles, task teams and sharing, stage mapping, the review
round flow, quality inspections with corrective actions and re-inspections, stop work, deadline extensions,
hand overs, leaving a task and help requests.

Run them on a throwaway site only: they switch the site's active Task workflow and some commit.
GitHub Actions runs them on a fresh version-16 site, with ERPNext, for every pull request and push
to `main` (`.github/workflows/ci.yml`), together with `ruff check`.

## Not in this version

- Performance points (EPS). The **Anant Activity** log records every stage change, review, inspection,
  hand over and extension so points can be added later without changing the core.

## License

MIT
