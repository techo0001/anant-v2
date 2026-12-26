# Anant v2: notes for working on this repo

Frappe version-16 app (`anant`), built on the standard Projects app. Task stays the record of the work; Anant adds task teams,
review levels, inspections and requests on top, using standard features wherever they exist
(role permissions, Quality Inspection Template and Reading, Service Level Agreement, Workflow,
Notification). Only build something of Anant's own when nothing standard does the job. Read `README.md` first, especially
"How it fits the standard Projects app" and "What `bench migrate` changes".

## Rules that are easy to break

- **Migrate must not change live behaviour.** `install.setup()` runs on every migrate. It may add
  what is missing; it must never switch or copy the live Task workflow, give permissions, or widen
  them. Nothing in Anant gives permissions to roles; that is Role Permission Manager. Records made
  once for a site (Service Level Agreements, Notifications, the request approval workflow) are
  made on install or by a patch, never again on migrate.
- **Separation of duties.** Nobody reviews, inspects or approves a task (or a request on it) they
  are on or were on (`team.involved_users`, `common.not_on_own_task`), and nobody acts at two
  review levels of one round (`levels.check_one_level`).
- **Permissions, not role names.** Check Anant permissions with `has_access(..., company=task.company)`
  (`services/access.py`); each is a doctype permission (`constants.ACCESS_RULES`). Give them with
  `access.grant`, which writes the same Custom DocPerm row Role Permission Manager does. Guest,
  All, Desk User and roles without desk access never count.
- **Feature switches are enforced on the server** (`settings.requires_feature`,
  `require_check_feature`), not only by hiding buttons.
- **Shares Anant gives outside the team go through `team.share_read(..., reason, reference)`** so
  they are taken back (`team.release`). Never `frappe.share.add_docshare` directly for that.
- **Request flags** (`frappe.flags.anant_*`) are cleared by `access.clears_acting_for` when an
  action ends; wrap new actions with it. Don't add new flags if an argument will do.
- **Lists filter before they limit** (projects, own tasks, closed tasks), so busy sites lose no rows.
- `services/stage_map.py` imports no other Anant service. Keep it that way; import it, not
  `workflows`, from new low-level code.
- `legacy/` is the one-time v1 import. Nothing in the normal path imports it.

## Standard screens first

Anant keeps no copy of what a standard screen holds. What a workflow state means to Anant lives
on the workflow (`Workflow Document State.anant_meaning` and friends, `workflows.build_map`
reads it per request); permissions live in Custom DocPerm; templates in Quality Inspection
Template. Don't add a doctype or a setup form for something the Workflow builder, Role
Permission Manager or a standard doctype can hold.

## Doctype and page JSON

Frappe re-syncs a doctype or page on migrate only when its `"modified"` is newer than the
database copy. Bump `"modified"` on every JSON change.

## Tests

`bench --site <throwaway-site> run-tests --app anant`. They switch the site's active workflow and
some commit (the backfill commits), so never run them on a real site. CI runs them on a fresh v16
site (`.github/workflows/ci.yml`). Add a test with every fix.

## Style

Python: tabs, `ruff check` clean (`pyproject.toml`). User-facing text is professional and wrapped in
`_()` / `__()`: Title Case for labels and buttons, sentences for messages, and the terms in README
("Wording"). Never rename a stored value (a status, a Select option) to change its wording: put
the words people should see in `anant/translations/en.csv`, and never a common word there, because it
applies to the whole desk.

Screens are built from the shared parts in `public/js/anant/ui.js` (`cards`, `panel`, `table`, `row_actions`,
`side`, `item`), one button per row and the rest in its menu.
