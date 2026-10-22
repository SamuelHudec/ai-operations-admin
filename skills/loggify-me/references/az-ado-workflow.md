# Azure CLI ADO Fetch Workflow

Use this workflow to fetch Azure DevOps activity through the local `az` CLI.

## Goal

Collect work items touched by the user in a date range and store a normalized snapshot at:
- `reports/ado-az-items.json`

## Prerequisites

- Azure CLI is installed.
- The `azure-devops` extension is installed.
- `az account show` succeeds for the target work account.
- Either Azure DevOps defaults are configured, or `ADO_ORG_URL` and project are available from config/env.

Useful checks:

```bash
az --version
az account show
az devops configure --list
```

## Script Flow

Run:

```bash
python3 skills/loggify-me/scripts/fetch_ado_via_az.py \
  --config config/loggify-me.yaml \
  --env-file skills/loggify-me/.credentials.env \
  --from-date YYYY-MM-DD \
  --to-date YYYY-MM-DD \
  --out-json reports/ado-az-items.json
```

The script:
- queries assigned work item IDs with `az boards query`
- fetches details with `az boards work-item show --expand relations`
- resolves parent epic IDs by walking parent links
- excludes epics, features, and items in `New`
- writes normalized JSON compatible with `plan_ado_clockify_fill.py`

## Notes

- The export format is documented in `references/ado-export-format.md`.
- If `az` is not authenticated for Azure DevOps, stop and report the login issue.
- ADO rows without `parent_epic_id` must not be applied to Clockify.
