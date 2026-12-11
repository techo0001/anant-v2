# Anant v2: notes for working on this repo

Frappe/ERPNext version-16 app (`anant`). Task stays the record of the work; Anant adds task teams,
review levels, inspections, requests and duties on top. Read `README.md` first, especially
"How it fits ERPNext" and "What `bench migrate` changes".

## Rules that are easy to break

- **Migrate must not change live behaviour.** `install.setup()` runs on every migrate. It may add
  what is missing; it must never switch or copy the live Task workflow, give duties, or widen
  permissions. Workflow maps only *propose* duties (`levels.review_duty_proposals`).
- **Separation of duties.** Nobody reviews, inspects or approves a task (or a request on it) they
  are on or were on (`team.involved_users`, `common.not_on_own_task`), and nobody acts at two
  review levels of one round (`levels.check_one_level`).
- **Duties, not role names.** Check duties with `has_duty(..., company=task.company)`. Guest, All,
  Desk User and roles without desk access never hold duties.
- **Feature switches are enforced on the server** (`settings.requires_feature`,
  `require_check_feature`), not only by hiding buttons.
- **Shares Anant gives outside the team go through `team.share_read(..., reason, reference)`** so
  they are taken back (`team.release`). Never `frappe.share.add_docshare` directly for that.
- **Request flags** (`frappe.flags.anant_*`) are cleared by `duties.clears_acting_for` when an
  action ends; wrap new actions with it. Don't add new flags if an argument will do.
- **Lists filter before they limit** (projects, own tasks, closed tasks), so busy sites lose no rows.
- `services/stage_map.py` imports no other Anant service. Keep it that way; import it, not
  `workflows`, from new low-level code.
- `legacy/` is the one-time v1 import. Nothing in the normal path imports it.

## Doctype and page JSON

Frappe re-syncs a doctype or page on migrate only when its `"modified"` is newer than the
database copy. Bump `"modified"` on every JSON change.

## Tests

`bench --site <throwaway-site> run-tests --app anant`. They switch the site's active workflow and
some commit (the backfill commits), so never run them on a real site. CI runs them on a fresh v16
site (`.github/workflows/ci.yml`). Add a test with every fix.

## Style

Python: tabs, `ruff check` clean (`pyproject.toml`). User-facing text in plain words, wrapped in
`_()` / `__()`.
