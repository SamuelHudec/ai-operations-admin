# ADO Export Input Format

`ado_tickets_by_day.py` reads normalized ADO data from JSON produced by `fetch_ado_via_az.py`.

Default path:
- `reports/ado-az-items.json`

Accepted root shapes:
1. Array of work items
2. Object with `work_items` array
3. Object with `items` array

## Required Fields Per Item

- `id` (number)
- at least one day field:
  - `touched_dates` (array of `YYYY-MM-DD`)
  - OR `activity_dates` (array of `YYYY-MM-DD`)
  - OR `changed_date` (ISO date/datetime)

## Optional Fields Used For Planning

- `title`
- `state`
- `type` or `work_item_type`
- `description`
- `comments` (array)
- `tags`
- `area_path`
- `iteration_path`
- `assigned_to`
- `assigned_to_email`
- `parent_epic`
- `parent_epic_id`
- `parent_id`
- `parent_type`
- `child_ids`

## Example

```json
{
  "source": "az-cli",
  "work_items": [
    {
      "id": 12345,
      "title": "Fix auth timeout",
      "state": "Active",
      "type": "Task",
      "description": "Investigate retry strategy for token refresh.",
      "comments": [],
      "tags": "auth;backend",
      "area_path": "Platform\\Identity",
      "iteration_path": "Sprint 45",
      "assigned_to": "Samuel EXT Hudec",
      "assigned_to_email": "extHudec@dr-max.global",
      "parent_epic": "Identity Reliability",
      "parent_epic_id": 67890,
      "touched_dates": ["2026-03-02", "2026-03-03"]
    }
  ]
}
```

## Ownership Filter

If assignee fields are present, `ado_tickets_by_day.py --only-assigned-to-me` excludes
items assigned to someone else. This is the recommended mode for personal Clockify fill.

## Personal Logging Rules

- include only items assigned to the user
- include items touched in the selected period, including items that were closed, done, or resolved during that period
- exclude stale terminal-state items that have no touched/activity date inside the selected period
- never log epics
- prefer child work items over parent planning items
- exclude true parent planning items such as epics and features unless explicitly requested
