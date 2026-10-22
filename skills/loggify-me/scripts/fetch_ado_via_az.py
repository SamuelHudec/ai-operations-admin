#!/usr/bin/env python3
"""Fetch assigned ADO work items via Azure CLI and write normalized JSON."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from sync_common import (
    build_config,
    load_yaml,
    parse_env_file,
    require_credentials,
    runtime_date_range,
)


def _run_az(args: list[str]) -> Any:
    result = subprocess.run(
        ["az", *args],
        text=True,
        capture_output=True,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"az command failed: {detail}")
    if not result.stdout.strip():
        return []
    return json.loads(result.stdout)


def _run_az_text(args: list[str]) -> str:
    result = subprocess.run(
        ["az", *args],
        text=True,
        capture_output=True,
    )
    if result.returncode:
        return ""
    return result.stdout


def _az_devops_defaults() -> dict[str, str]:
    output = _run_az_text(["devops", "configure", "--list"])
    defaults: dict[str, str] = {}
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if " = " not in line:
            continue
        key, value = line.split(" = ", 1)
        defaults[key.strip()] = value.strip()
    return defaults


def _wiql_quote(value: str) -> str:
    return value.replace("'", "''")


def _identity_name(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("displayName") or "")
    return str(value or "")


def _identity_email(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("uniqueName") or "")
    return ""


def _work_item_id_from_relation_url(url: str) -> int | None:
    raw = url.rstrip("/").rsplit("/", 1)[-1]
    try:
        return int(raw)
    except ValueError:
        return None


def _show_work_item(work_item_id: int, cache: dict[int, dict[str, Any] | None]) -> dict[str, Any] | None:
    if work_item_id not in cache:
        cache[work_item_id] = _run_az(
            [
                "boards",
                "work-item",
                "show",
                "--id",
                str(work_item_id),
                "--expand",
                "relations",
                "-o",
                "json",
            ]
        )
    return cache[work_item_id]


def _parent_id_from_relations(work_item: dict[str, Any]) -> int | None:
    for relation in work_item.get("relations") or []:
        if relation.get("rel") != "System.LinkTypes.Hierarchy-Reverse":
            continue
        parent_id = _work_item_id_from_relation_url(str(relation.get("url") or ""))
        if parent_id is not None:
            return parent_id
    return None


def _resolve_parent_epic(
    work_item: dict[str, Any],
    cache: dict[int, dict[str, Any] | None],
) -> tuple[int | None, str, int | None, str, str]:
    fields = work_item.get("fields") or {}
    parent_id = fields.get("System.Parent") or _parent_id_from_relations(work_item)
    if not parent_id:
        return None, "", None, "", ""
    parent_id = int(parent_id)
    parent = _show_work_item(parent_id, cache)
    if not parent:
        return None, "", parent_id, "", ""

    parent_fields = parent.get("fields") or {}
    parent_title = str(parent_fields.get("System.Title") or "")
    parent_type = str(parent_fields.get("System.WorkItemType") or "")
    if parent_type.casefold() == "epic":
        return parent_id, parent_title, parent_id, parent_title, parent_type

    grandparent_id = parent_fields.get("System.Parent") or _parent_id_from_relations(parent)
    if grandparent_id:
        grandparent_id = int(grandparent_id)
        grandparent = _show_work_item(grandparent_id, cache)
        if grandparent:
            grandparent_fields = grandparent.get("fields") or {}
            if str(grandparent_fields.get("System.WorkItemType") or "").casefold() == "epic":
                return (
                    grandparent_id,
                    str(grandparent_fields.get("System.Title") or ""),
                    parent_id,
                    parent_title,
                    parent_type,
                )

    return parent_id, parent_title, parent_id, parent_title, parent_type


def _extract_touched_dates(
    fields: dict[str, Any],
    start_date: dt.date,
    end_date: dt.date,
) -> list[str]:
    touched: list[str] = []
    for field_name in ("System.ChangedDate", "Microsoft.VSTS.Common.ClosedDate"):
        raw = str(fields.get(field_name) or "")[:10]
        if not raw:
            continue
        try:
            day = dt.date.fromisoformat(raw)
        except ValueError:
            continue
        if start_date <= day <= end_date and raw not in touched:
            touched.append(raw)
    return touched


def _build_wiql(project: str, owner_email: str, owner_name: str, changed_since: dt.date | None) -> str:
    identity_filter = ""
    if owner_name and owner_email:
        identity_filter = (
            "AND [System.AssignedTo] = "
            f"'{_wiql_quote(owner_name)} <{_wiql_quote(owner_email)}>'"
        )
    elif owner_name:
        identity_filter = f"AND [System.AssignedTo] CONTAINS '{_wiql_quote(owner_name.split()[0])}'"
    elif owner_email:
        identity_filter = f"AND [System.AssignedTo] CONTAINS '{_wiql_quote(owner_email.split('@')[0])}'"

    changed_filter = ""
    if changed_since:
        changed_filter = f"AND [System.ChangedDate] >= '{changed_since.isoformat()}'"

    return (
        "SELECT [System.Id] FROM WorkItems "
        f"WHERE [System.TeamProject] = '{_wiql_quote(project)}' "
        f"{identity_filter} "
        "AND [System.State] <> 'New' "
        f"{changed_filter} "
        "ORDER BY [System.ChangedDate] DESC"
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    start_date, end_date, requested_end_date = runtime_date_range(
        from_date=args.from_date,
        to_date=args.to_date,
    )
    env_values = parse_env_file(Path(args.env_file))
    creds = require_credentials(env_values)
    raw_cfg = load_yaml(Path(args.config))
    cfg = build_config(raw_cfg, creds)

    az_defaults = _az_devops_defaults()
    project = args.project or cfg.ado_project or az_defaults.get("project", "")
    if not project:
        raise ValueError("ADO project is missing. Configure az defaults or set sources.ado.project.")

    owner_email = args.owner_email or env_values.get("ADO_USER_EMAIL", "")
    owner_name = args.owner_name or env_values.get("ADO_USER_NAME", "")
    if not owner_email and not owner_name:
        raise ValueError("Set ADO_USER_EMAIL or ADO_USER_NAME for assigned-item filtering.")

    changed_since = start_date - dt.timedelta(days=max(0, int(args.lookback_days)))
    wiql = _build_wiql(project, owner_email, owner_name, changed_since)
    query_args = ["boards", "query", "--wiql", wiql, "-o", "json"]
    organization = cfg.ado_org_url or az_defaults.get("organization", "")
    if organization:
        query_args.extend(["--organization", organization])
    if project:
        query_args.extend(["--project", project])
    refs = _run_az(query_args)
    ids = [int(item["id"]) for item in refs if isinstance(item, dict) and item.get("id")]
    if args.max_items:
        ids = ids[: int(args.max_items)]

    cache: dict[int, dict[str, Any] | None] = {}
    items: list[dict[str, Any]] = []
    excluded_types = {"epic", "feature"}
    allowed_states = {
        state.strip().casefold()
        for state in args.states.split(",")
        if state.strip()
    }

    for work_item_id in ids:
        work_item = _show_work_item(work_item_id, cache)
        if not work_item:
            continue
        fields = work_item.get("fields") or {}
        state = str(fields.get("System.State") or "")
        item_type = str(fields.get("System.WorkItemType") or "")
        if state.casefold() == "new":
            continue
        if allowed_states and state.casefold() not in allowed_states:
            continue
        if item_type.casefold() in excluded_types:
            continue

        touched_dates = _extract_touched_dates(fields, start_date, end_date)
        if not touched_dates:
            continue

        parent_epic_id, parent_epic, parent_id, parent_title, parent_type = _resolve_parent_epic(
            work_item,
            cache,
        )
        assigned_to = fields.get("System.AssignedTo")
        items.append(
            {
                "id": int(work_item_id),
                "title": str(fields.get("System.Title") or ""),
                "state": state,
                "type": item_type,
                "description": str(fields.get("System.Description") or ""),
                "comments": [],
                "tags": str(fields.get("System.Tags") or ""),
                "area_path": str(fields.get("System.AreaPath") or ""),
                "iteration_path": str(fields.get("System.IterationPath") or ""),
                "assigned_to": _identity_name(assigned_to),
                "assigned_to_email": _identity_email(assigned_to),
                "parent_epic": parent_epic,
                "parent_epic_id": parent_epic_id,
                "parent_id": parent_id,
                "parent_title": parent_title,
                "parent_type": parent_type,
                "child_ids": [],
                "touched_dates": touched_dates,
                "changed_date": fields.get("System.ChangedDate"),
                "closed_date": fields.get("Microsoft.VSTS.Common.ClosedDate"),
            }
        )

    output = {
        "source": "az-cli",
        "range": {"from": start_date.isoformat(), "to": end_date.isoformat()},
        "requested_to_date": requested_end_date.isoformat(),
        "work_items": items,
    }
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/loggify-me.yaml")
    parser.add_argument("--env-file", default="skills/loggify-me/.credentials.env")
    parser.add_argument("--from-date", default=None)
    parser.add_argument("--to-date", default=dt.date.today().isoformat())
    parser.add_argument("--project", default=None)
    parser.add_argument("--owner-email", default=None)
    parser.add_argument("--owner-name", default=None)
    parser.add_argument("--lookback-days", type=int, default=14)
    parser.add_argument("--max-items", type=int, default=100)
    parser.add_argument(
        "--states",
        default="Active,Review,In Review,Blocked,Closed,Done,Resolved",
    )
    parser.add_argument("--out-json", default="reports/ado-az-items.json")
    args = parser.parse_args()

    result = run(args)
    print(f"Range: {result['range']['from']} -> {result['range']['to']}")
    if result["range"]["to"] != result.get("requested_to_date"):
        print(
            f"Requested to-date {result['requested_to_date']} is in the future; "
            f"capped to today {result['range']['to']}."
        )
    print(f"ADO source: az CLI")
    print(f"Work items exported: {len(result['work_items'])}")
    for item in result["work_items"]:
        print(
            f"- {item['id']} {item['touched_dates']} [{item['type']}] "
            f"{item['title']} ({item['state']}) epic={item.get('parent_epic_id')}"
        )

    if args.out_json:
        out = Path(args.out_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Saved JSON: {out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
