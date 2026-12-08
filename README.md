# Anant

Anant adds task teams, reviews, quality and safety checks, deadline extensions, hand overs and help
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
| 20 Anant doctypes | `anant/anant/doctype/` (standard doctype files, nothing kept only in the database) |
| 7 roles, 6 role profiles | `anant/fixtures/` |
| 5 data fields on Task (`anant_stage`, `anant_team`, `anant_task_size`, `anant_checks_required`, `anant_review_round`) plus two tabs and a panel | `anant/install.py` (`create_custom_fields`) |
| 3 fields on Quality Action (`anant_task`, `anant_check_doctype`, `anant_check`) | `anant/install.py` |
| Create and write on Quality Action for the inspector roles; select and read on Project for every role that holds a duty | Custom DocPerm rows, visible in Role Permission Manager |
| 3 ready-made Task workflows (Simple, With Review, With Review and Checks), all inactive | `anant/install.py`, created only if missing |
| Default duties table in Anant Settings, every optional feature off | `anant/install.py` |
| "Anant Stages" Kanban board on Task (standard ERPNext Kanban, one column per stage) | `anant/anant/doctype/task/kanban_board/` |
| Workspace, sidebar and 10 desk pages | `anant/anant/workspace/`, `anant/anant/sidebar/`, `anant/anant/page/` |

Uninstall removes the Task and Quality Action fields, Anant's Custom DocPerm rows and the workflow maps.

## How it fits ERPNext

- **Task stays the record of the work.** Anant reacts to Task through document events registered in
  one place (`anant/events/task.py`). It never overrides ERPNext classes, forms or whitelisted methods.
- **Workflows are ERPNext workflows.** Build a Task workflow in ERPNext's Workflow screen, then map
  each state to one of Anant's six stages in **Anant Setup > Workflows** (Not started, In progress, In
  review, Changes needed, Done, Cancelled). Anant only switches a workflow on after you confirm.
  If someone edits the workflow later, its map is marked "Needs review".
- **Permissions are ERPNext permissions.** Role Permissions decide what each role may do, User
  Permissions on Company and Project decide which records people see. Task team members get the task
  shared with them.
- **Duties, not role names.** Code checks duties (for example "Decide on reviews and approve
  requests"). Anant Settings maps duties to roles, so your own roles (Site Head, Junior Engineer)
  work without code changes. Screens follow duties too.
- **Quality Action is reused** for corrective actions from failed quality and safety checks.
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
  otherwise, with the same review and check rules as every other move.
- **No site names in code.** Features switch on and off in Anant Settings.

## Moving from Anant v1

**Anant Setup > Import from v1** brings records from the old Anant app into v2. It reads the v1
tables directly, so it works after the v1 code is gone. Press **Dry run** first: it writes nothing
and shows what would come in, what is skipped and what needs a look. Then press **Import**.

| v1 | v2 |
| --- | --- |
| Task users (Task Owner, Co-Owner) | Task team (Owner, Helper) |
| Safety inspection templates, quality inspection templates in use | Check templates |
| Task review rounds | Review rounds |
| Task quality and safety inspections (a current Safety Hold keeps work stopped) | Quality and safety checks |
| EPS timeline extensions (not drafts) | Deadline extensions |
| Task exit requests | Leave this task requests |
| Task collaboration requests | Help requests |
| Task events and exit events | Activity log |

Open v1 items arrive open, and finished ones arrive with their final result as history. v1 records
are never changed. Each imported record is noted in **Anant Import Record**, so running the import
again only adds what is new. Once the result is checked, **Make v1 records read-only** removes write,
create and delete from the v1 doctypes. From the command line:

```bash
bench --site <site> execute anant.services.v1_import.run --kwargs "{'dry_run': 1}"
```

## Screens

| Screen | Who sees it (by duty) |
| --- | --- |
| My Work | Work on tasks |
| Team Board, Approvals | Decide on reviews and approve requests |
| Stage board (Kanban on Task) | Everyone who can see tasks |
| Review Queue | Review submitted work, Decide |
| Quality checks | Carry out quality checks, Decide |
| Safety checks | Carry out safety checks, Decide |
| Reports | View reports, Decide |
| Anant Setup, Setup Wizard | Manage Anant setup |

The Task form gains a stage track, a **Task** menu (Ask for help, Ask for more time, Hand over task,
Leave this task), a primary button for the next workflow step, and **Task team** and **Reviews and
checks** tabs.

## Code layout

```
anant/
  constants.py        roles, duties, stages, pages
  install.py          install, migrate and uninstall steps
  events/task.py      the single Task event dispatcher
  services/           business rules: duties, team, workflows, reviews, checks, requests, activity
  api/                whitelisted endpoints for the screens (each checks access first)
  anant/doctype/      the 19 doctypes
  anant/page/         desk pages
  public/js/          shared UI, dialogs, Task form additions
  tests/              end-to-end tests
```

## Tests

```bash
bench --site <test-site> set-config allow_tests true
bench --site <test-site> run-tests --app anant
```

The tests cover install, duties and custom roles, task teams and sharing, stage mapping, the review
round flow, quality checks with corrective actions and re-checks, stop work, deadline extensions,
hand overs, leaving a task and help requests.

## Not in this version

- Performance points (EPS). The **Anant Activity** log records every stage change, review, check,
  hand over and extension so points can be added later without changing the core.
- Moving data from Anant v1. The design keeps v1's records in mind; the import comes in a later phase.

## License

MIT
