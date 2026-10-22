# Process Sketch (Phase 1: ADO + Clockify)

## Goal

Create a reliable plan of what days need filling in Clockify, then list ADO tickets worked on for service days and `Unavailability` entries for non-service time.

## End-to-end flow

1. Credential check
- Verify `CLOCKIFY_WORKSPACE_ID`, `CLOCKIFY_API_KEY`, `WORK_DAYS`, `DAILY_TARGET_HOURS`.
- Fail early with clear missing keys list.
- If the user did not specify a date range, default to the current workweek through today.

2. Clockify coverage scan
- Read existing Clockify time entries for the date range.
- Apply personal working-day rules from config.
- If the user explicitly requested dates outside configured workdays, include those dates for this run rather than treating the config as a hard stop.
- Cap effective end date to today (never plan future days).
- Compute which workdays are below target hours.
- For completed month ranges, verify the total logged hours match the configured monthly target.
- Treat configured `schedule.unavailability_weekdays` and `schedule.unavailability_dates` as target-bearing days that must be filled with `Unavailability`, not skipped.

3. Calendar activity collection
- Use Apple Calendar ICS export/subscription to get meetings in range.
- Preferred source: Outlook Web published ICS URL stored in `CALENDAR_ICS_URL`.
- If publish option is unavailable in Outlook Web, export `.ics` manually and use `CALENDAR_ICS_FILE`.
- Export normalized events to `reports/calendar-events.json`.
- Identify ceremony meetings using configured keywords.

4. ADO activity collection
- Use Azure CLI to collect assigned/touched work items in the date range.
- Export normalized result to `reports/ado-az-items.json`.
- Enrich each ticket with description, comments, and parent epic.
- Group tickets by touched day.
- Exclude items with state `New`.
- For personal Clockify fill, include only items assigned to the user.
- For personal Clockify fill, include assigned items touched in the selected period, including items that were closed, done, or resolved during that period.
- Prefer child work items for logging and never log epics.
- By default, include the user's assigned touched work items, including active, review, closed, done, and resolved tasks, user stories, and improvement stories. Exclude only true parent planning items such as epics and features unless the user explicitly asks to include them.
- This step uses `az boards query` and `az boards work-item show`.

5. Plan build
- Keep only missing Clockify days.
- Attach grouped ADO tickets and ceremony meetings to those days.
- Mark recurring part-time days, leave, holiday, and other non-service dates as unavailability days when they are configured in `schedule.unavailability_weekdays` or `schedule.unavailability_dates`.
- If a regular unavailability weekday is swapped with a different day, make the worked date a service date and the replacement non-worked date an unavailability date for that run.
- If a missing day has no same-day eligible ADO item but the requested range has eligible assigned touched work items, reuse that range ticket pool so the day can still be filled to the configured target.
- Output readable plan and JSON artifact.

6. Review and corrections
- Show generated plan to user.
- Ask if corrections are needed.
- Save corrections to a separate file.
- Only continue to apply step after plan is accepted.

7. Rule-based log suggestion
- Apply planning rules (for example max single block 6h).
- Insert calendar meetings first using actual meeting start/end slots.
- Clean up duplicate calendar events that resolve to the same local day, time window, and title before building final suggestions.
- Enforce block sizes between 1h and 6h.
- Fill remaining target minutes with ADO blocks around occupied meeting slots.
- For unavailability days, skip ADO allocation and service calendar entries; fill missing target minutes with Clockify rows described as `Unavailability`.
- Generate exactly one continuous `Unavailability` row per unavailability day; do not split it by `max_block_hours` or other service-work block sizing rules.
- Generate suggested Clockify log blocks in table and JSON.
- Create one-sentence descriptions per ticket/day.
- If same ticket spans multiple days, generate varied descriptions by day.
- Ask for corrections and store them.
- Carry `parent_epic_id` into each suggested row for downstream Clockify tagging.

8. Later (next phases)
- Allocation logic for exact minutes per ticket.
- Write accepted suggestions to Clockify with API payload validation.
- Add calendar and holiday adapters.
- Ensure each written Clockify entry has tag `<parent_epic_id>` (epic number only).
- Ensure leave, holidays, and other non-service rows are written as `Unavailability`.

## Script boundaries

- `check_credentials.py`: validate required secrets.
- `clockify_reported_days.py`: days-to-fill from Clockify + schedule config. If no `--from-date` is given, default to the current workweek start rather than the first day of the month.
- `fetch_ado_via_az.py`: export assigned/touched ADO work items using Azure CLI.
- `ado_tickets_by_day.py`: ticket details grouped by day from normalized ADO JSON.
- `plan_ado_clockify_fill.py`: combine Clockify output + normalized ADO output into one plan.
- `fetch_calendar_via_ics.py`: fetch calendar JSON from ICS file or URL.
- `review_plan.py`: interactive review and correction capture.
- `suggest_clockify_logs.py`: enforce block rules and propose final log rows.
- `write_clockify_logs.py`: dry-run/apply writer for accepted suggestion table.
