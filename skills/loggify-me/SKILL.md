---
name: loggify-me
description: Use this skill when the user wants to fill or backfill Clockify time entries from ADO work items and calendar meetings using the configured personal schedule, stored credentials, and Clockify mappings.
---

# Loggify Me

Use this skill to generate and optionally write Clockify entries for a date range.

Typical requests:
- "Fill Clockify for this week from ADO and meetings."
- "Backfill last month."
- "Sync missing days only."

## Execution mode

- Run the workflow directly as the agent.
- Do not ask the user to run commands in the normal flow.
- Ask only for missing credentials, missing source data, plan corrections, or final apply confirmation.

## What to load

Read only what is needed:
- [references/config.md](references/config.md) for config and mapping behavior
- [references/security.md](references/security.md) for credential handling
- [references/process.md](references/process.md) for workflow boundaries
- [references/az-ado-workflow.md](references/az-ado-workflow.md) when fetching ADO items through Azure CLI
- [references/ado-export-format.md](references/ado-export-format.md) when validating or normalizing ADO export JSON
- [assets/config.template.yaml](assets/config.template.yaml) when creating or repairing config

## Required inputs

Before syncing, confirm:
- `config/loggify-me.yaml` exists or can be created
- `skills/loggify-me/.credentials.env` has required Clockify and calendar values
- ADO activity can be exported with Azure CLI to `reports/ado-az-items.json`

Default assumptions when the user just says `loggify-me`:
- date range defaults to the current workweek through today in the user's timezone
- use env-backed values from `skills/loggify-me/.credentials.env` when YAML still contains placeholders
- only stop to ask the user if credentials are missing, the ADO export is missing, or apply confirmation is needed

Important local values:
- `CLOCKIFY_DEFAULT_PROJECT_ID`
- `WORK_DAYS`
- `DAILY_TARGET_HOURS`
- optional `USER_TIMEZONE`
- one calendar source:
  - `CALENDAR_ICS_URL`
  - or `CALENDAR_ICS_FILE`

## Workflow

1. Validate credentials and config. Treat env-backed values as the runtime source of truth when YAML still contains template placeholders.
2. Find missing Clockify days in the requested range and reconcile the period total against the configured monthly/workday target.
3. Fetch calendar events for that range.
4. Fetch ADO work items through Azure CLI and save normalized export.
5. Build the fill plan for missing days only.
6. Suggest Clockify log rows from meetings plus ADO work, and use `Unavailability` for configured leave, holidays, or any other time when services were not provided.
7. Always clean up duplicate or overlapping duplicate calendar suggestions before any apply step.
8. Always list the suggested logs in the response for inspection before any apply step.
9. Run a dry-run writer and show the final table.
10. Ask for confirmation before `--apply`.

## Current behavior

- Scope is ADO via Azure CLI, calendar via ICS, and Clockify.
- Future dates are skipped by default. If the user explicitly asks to write future entries, dry-run first and then pass `--allow-future` to `write_clockify_logs.py` only for that approved run.
- By default, log only configured workdays. If the user explicitly asks to log other dates or days, honor that request for the run by adding those dates to `include_dates` or passing `--include-dates`; do not require a permanent config change unless they ask for one.
- Total Clockify hours for each completed month must match the configured target hours for that month. Do not leave target hours unlogged just because the user was on leave, a public holiday, or otherwise not providing services.
- Any time not spent providing services must be logged in Clockify as `Unavailability`. Use configured `schedule.unavailability_weekdays` for recurring part-time non-service weekdays and `schedule.unavailability_dates` for one-off leave, holidays, or swapped days. Create `Unavailability` rows instead of ADO rows for those dates.
- `Unavailability` rows must use the Clockify project named `Unavailability`, never the default service project such as Dynamic Pricing. If the project cannot be resolved by name, stop and report it.
- If a regular non-service weekday is swapped with another day, treat the worked day as a service day using `include_dates` and put the replacement non-worked day in `unavailability_dates`.
- Personal logging plans must include only items assigned to the user.
- Personal logging plans must include items assigned to the user that were touched in the requested period, including items closed, done, or resolved during that period.
- Prefer child work items for ADO logging and never log epics.
- By default, include the user's assigned touched work items when building the fill plan, including active, review, closed, done, and resolved tasks, user stories, and improvement stories. Exclude only true parent planning layers such as epics and features unless the user explicitly asks to include them.
- Daily logged time must reach the configured target for each missing workday whenever there is at least one eligible assigned touched work item in the requested range.
- If a missing day has no same-day eligible ADO touch, reuse the eligible ticket pool from the requested range before leaving the day underfilled.
- Calendar meetings are logged first at their real time.
- Duplicate calendar events with the same local day, time window, and title must be collapsed before apply.
- Remaining time is filled with ADO blocks around meetings.
- On `Unavailability` weekdays/dates, skip ADO allocation and calendar service entries; fill the missing target minutes with `Unavailability`.
- `Unavailability` must be emitted as one continuous block per day, even when it exceeds the normal max ADO block size.
- Repeated logs for the same ADO ticket should prefer larger available blocks when possible.
- ADO log description should use only the work item ID, for example `205015`.
- ADO log rows must carry `parent_epic_id`.
- Clockify tag for ADO rows should be the parent epic ID only.
- Always dry-run before apply.
- Always clean up duplicate meeting suggestions before apply.
- Always list the suggested logs explicitly so the user can inspect them before apply.

## Main scripts

- `scripts/check_credentials.py`
- `scripts/clockify_reported_days.py`
- `scripts/fetch_calendar_via_ics.py`
- `scripts/fetch_ado_via_az.py`
- `scripts/plan_ado_clockify_fill.py`
- `scripts/suggest_clockify_logs.py`
- `scripts/write_clockify_logs.py`

Use the scripts instead of re-implementing the workflow.

## Guardrails

- Never print full secrets.
- Never store credentials in tracked files.
- Never write future-dated entries unless the user explicitly asks for future logging and the writer is run with `--allow-future` after dry-run inspection.
- If an ADO row is missing `parent_epic_id`, stop and report it.
- If data is missing or ambiguous, report the issue instead of guessing.

## Output contract

When using this skill, return:
1. A short execution summary.
2. Any unresolved items needing user action.
3. The suggested logs listed explicitly for inspection.
4. The dry-run or apply result, including visible Clockify tag output for ADO rows.
