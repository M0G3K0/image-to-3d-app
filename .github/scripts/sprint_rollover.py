#!/usr/bin/env python3
"""Reconcile an expired Project iteration and carry its unfinished Issues forward."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from board_lifecycle import GitHubAPI, GitHubAPIError


SPRINT_FIELD_NAME = "sprint"
STATUS_FIELD_NAME = "Status"
CUTOVER_RECORD_ISSUE = 52
INITIAL_COMPLETED_TRANSITION = ("ITM-001", "ITM-002")
MARKER_PREFIX = "<!-- sprint-rollover:v1 "
MARKER_RE = re.compile(r"<!-- sprint-rollover:v1 (\{[^\n]*\}) -->")
ITERATION_TITLE_RE = re.compile(r"^(.*?)(\d+)$")
DEFAULT_CAPACITY_SP = Decimal("50")
DECISION_VALUES = {"Todo", "In review", "Done"}
SP_FIELD_NAMES = {"sp", "story points", "story point", "ストーリーポイント"}
REVIEW_ORDER_FIELD_NAMES = {
    "review order", "レビュー順", "レビュー順序", "着手順",
}


class RolloverBlocked(RuntimeError):
    def __init__(self, message: str, blockers: list[str] | None = None):
        super().__init__(message)
        self.blockers = blockers or []


@dataclass(frozen=True)
class Iteration:
    id: str
    title: str
    start: date
    duration: int

    @property
    def end(self) -> date:
        # Projects treats the end as exclusive: a 7-day iteration starting Monday
        # is complete at 00:00 UTC on the following Monday.
        return self.start + timedelta(days=self.duration)

    def mutation_value(self) -> dict[str, Any]:
        value = {"title": self.title, "startDate": self.start.isoformat(), "duration": self.duration}
        if not self.id.startswith("pending"):
            value["id"] = self.id
        return value


def classify_item(state: str | None, status: str | None) -> str:
    """Return keep, move, or conflict according to the approved four-state rule."""
    normalized_state = (state or "").upper()
    if normalized_state == "CLOSED" and status == "Done":
        return "keep"
    if normalized_state == "OPEN" and status != "Done":
        return "move"
    return "conflict"


def parse_iteration(raw: dict[str, Any]) -> Iteration:
    try:
        item = Iteration(
            id=str(raw["id"]),
            title=str(raw["title"]),
            start=date.fromisoformat(str(raw["startDate"])),
            duration=int(raw["duration"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise GitHubAPIError(f"イテレーション設定が不正: {raw!r}") from error
    if item.duration <= 0:
        raise GitHubAPIError(f"イテレーションの期間が正でない: {item.title}")
    return item


def next_iteration_title(title: str) -> str:
    match = ITERATION_TITLE_RE.fullmatch(title)
    if not match:
        raise RolloverBlocked(
            f"次イテレーション名を自動生成できない: {title!r}。名前の規則を確認してください。"
        )
    prefix, digits = match.groups()
    return f"{prefix}{int(digits) + 1:0{len(digits)}d}"


def validate_successor(source: Iteration, target: Iteration) -> None:
    if target.start < source.end:
        raise RolloverBlocked(
            f"期間が重複している: {source.title} の終了日 {source.end} に対し "
            f"{target.title} は {target.start} に始まる。"
        )
    if target.start > source.end:
        raise RolloverBlocked(
            f"期間に空白がある: {source.title} の終了日 {source.end} と "
            f"{target.title} の開始日 {target.start} が連続していない。"
        )


def parse_record_marker(body: str) -> dict[str, Any] | None:
    match = MARKER_RE.search(body)
    if not match:
        return None
    try:
        result = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return result if isinstance(result, dict) and result.get("version") == 1 else None


def decimal_value(value: Any, *, default: Decimal | None = None) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default
    if not result.is_finite():
        return default
    return result


def display_decimal(value: Decimal) -> int | str:
    normalized = value.normalize()
    return int(normalized) if normalized == normalized.to_integral_value() else format(normalized, "f")


def parse_capacity_override(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    value = decimal_value(raw)
    if value is None or value < 0:
        raise ValueError("目安の手動上書きは0以上の数値で指定してください")
    return value


def capacity_override_for_event(event_name: str, raw: str | None) -> Decimal | None:
    value = parse_capacity_override(raw)
    if value is not None and event_name != "workflow_dispatch":
        raise ValueError("消化の目安の手動上書きはworkflow_dispatchでのみ指定できます")
    return value


def sort_review_order(item: dict[str, Any]) -> tuple[Any, ...]:
    """Order set review-order values first; unset values are last, then issue number."""
    number = int(item.get("number") or 0)
    value = item.get("review_order")
    if value is None or (isinstance(value, str) and not value.strip()):
        return (1, 0, Decimal(0), number)
    numeric = decimal_value(value)
    if numeric is not None:
        return (0, 0, numeric, number)
    return (0, 1, str(value).strip().casefold(), number)


def summarize_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    points = [decimal_value(item.get("story_points")) for item in items]
    return {
        "count": len(items),
        "sp": display_decimal(sum((point or Decimal(0) for point in points), Decimal(0))),
        "unestimated": sum(point is None for point in points),
        "issues": sorted(int(item["number"]) for item in items if item.get("number") is not None),
    }


def plan_input_snapshot(source_id: str, target: Iteration, provisional: Iteration,
                        items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Capture the fields that affect allocation, excluding iteration moves themselves."""
    window = {source_id, target.id, provisional.id}
    snapshot = []
    for item in items:
        if item.get("iteration_id") not in window:
            continue
        points = decimal_value(item.get("story_points"))
        order = item.get("review_order")
        numeric_order = decimal_value(order)
        snapshot.append({
            "item_id": str(item.get("id")),
            "number": item.get("number"),
            "repository": str(item.get("repository") or ""),
            "content_type": item.get("content_type"),
            "state": item.get("state"),
            "status": item.get("status"),
            "decision": item.get("decision"),
            "story_points": display_decimal(points) if points is not None else None,
            "review_order": display_decimal(numeric_order) if numeric_order is not None
            else (str(order) if order is not None else None),
            "archived": bool(item.get("archived")),
        })
    return sorted(snapshot, key=lambda item: item["item_id"])


def choose_capacity(history: list[dict[str, Any]], override: Decimal | None = None) -> tuple[Decimal, str, list[dict[str, Any]]]:
    valid = [entry for entry in history if decimal_value(entry.get("consumed_sp")) is not None]
    recent = valid[-3:]
    average = (sum((decimal_value(entry["consumed_sp"]) or Decimal(0) for entry in recent), Decimal(0))
               / Decimal(3)) if len(recent) == 3 else DEFAULT_CAPACITY_SP
    if override is not None:
        return override, "manual_override", recent
    if len(recent) == 3:
        return average, "moving_average_3", recent
    return DEFAULT_CAPACITY_SP, "provisional_50", recent


def plan_distribution(source_id: str, target: Iteration, provisional: Iteration,
                      items: list[dict[str, Any]], capacity: Decimal,
                      repo: str) -> dict[str, Any]:
    """Plan the two-sprint allocation using a single Project snapshot."""
    window = {source_id, target.id, provisional.id}
    blockers: list[str] = []
    source_completed: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for item in items:
        if item.get("iteration_id") not in window:
            continue
        label = f"#{item['number']}" if item.get("number") is not None else item.get("title", "Project項目")
        if item.get("content_type") != "Issue":
            if item.get("iteration_id") == source_id:
                blockers.append(f"{label}: Issue以外のProject項目（{item.get('content_type') or '内容なし'}）が旧スプリントにある")
            continue
        if str(item.get("repository") or "").casefold() != repo.casefold():
            classification = classify_item(item.get("state"), item.get("status"))
            if item.get("iteration_id") == source_id or classification != "keep":
                blockers.append(
                    f"{label}: 対象リポジトリ外のIssueが再配分範囲にある"
                    f"（{item.get('repository') or '不明'}）"
                )
            continue
        classification = classify_item(item.get("state"), item.get("status"))
        if classification == "conflict":
            blockers.append(f"{label}: Issueの状態とStatusが矛盾（state={item.get('state')}, Status={item.get('status') or '未設定'}）")
        elif classification == "keep":
            if item.get("iteration_id") == source_id:
                source_completed.append(item)
        else:
            candidates.append(item)

    protected = [item for item in candidates
                 if item.get("status") == "In Progress" or item.get("decision") == "In review"]
    protected_ids = {str(item["id"]) for item in protected}
    unestimated = [item for item in candidates if decimal_value(item.get("story_points")) is None]
    unestimated_ids = {str(item["id"]) for item in unestimated}
    next_items = {str(item["id"]): item for item in [*protected, *unestimated]}
    next_points = sum((decimal_value(item.get("story_points")) or Decimal(0)
                       for item in protected), Decimal(0))
    remaining = sorted(
        [item for item in candidates
         if str(item["id"]) not in protected_ids and str(item["id"]) not in unestimated_ids],
        key=sort_review_order,
    )
    provisional_items: dict[str, dict[str, Any]] = {}
    if next_points > capacity:
        provisional_items.update({str(item["id"]): item for item in remaining})
    else:
        overflow = False
        for item in remaining:
            points = decimal_value(item.get("story_points")) or Decimal(0)
            if overflow or next_points + points > capacity:
                overflow = True
                provisional_items[str(item["id"])] = item
            else:
                next_items[str(item["id"])] = item
                next_points += points

    assignments: dict[str, str] = {}
    operations: list[dict[str, Any]] = []
    for item_id, item in next_items.items():
        assignments[item_id] = target.title
        if item.get("iteration_id") != target.id:
            if item.get("archived"):
                blockers.append(f"#{item.get('number')}: Project項目がアーカイブ済みで付け替えられない")
            else:
                operations.append({"item_id": item_id, "number": int(item["number"]),
                                   "from_iteration_id": item.get("iteration_id"),
                                   "target_title": target.title})
    for item_id, item in provisional_items.items():
        assignments[item_id] = provisional.title
        if item.get("iteration_id") != provisional.id:
            if item.get("archived"):
                blockers.append(f"#{item.get('number')}: Project項目がアーカイブ済みで付け替えられない")
            else:
                operations.append({"item_id": item_id, "number": int(item["number"]),
                                   "from_iteration_id": item.get("iteration_id"),
                                   "target_title": provisional.title})
    operations.sort(key=lambda item: (item["number"], item["item_id"]))
    return {
        "blockers": blockers,
        "source_completed": source_completed,
        "candidates": candidates,
        "assignments": assignments,
        "planned_items": operations,
        "planned": sorted(item["number"] for item in operations),
        "distribution": {
            "completed_remain": summarize_items(source_completed),
            "next": summarize_items(list(next_items.values())),
            "provisional": summarize_items(list(provisional_items.values())),
        },
    }


class SprintRollover:
    PROJECT_QUERY = """
    query($projectId: ID!) {
      node(id: $projectId) {
        ... on ProjectV2 {
          id
          fields(first: 100) {
            nodes {
              __typename
              ... on ProjectV2FieldCommon { id name dataType }
              ... on ProjectV2SingleSelectField { id name dataType options { id name } }
              ... on ProjectV2IterationField {
                id name
                configuration {
                  duration
                  iterations { id title startDate duration }
                  completedIterations { id title startDate duration }
                }
              }
            }
          }
        }
      }
    }
    """
    ITEMS_QUERY = """
    query($projectId: ID!, $after: String) {
      node(id: $projectId) {
        ... on ProjectV2 {
          id
          items(first: 100, after: $after) {
            nodes {
              id isArchived
              content {
                __typename
                ... on Issue { id number title state repository { nameWithOwner } }
                ... on PullRequest { id number title state repository { nameWithOwner } }
                ... on DraftIssue { title }
              }
              fieldValues(first: 100) {
                nodes {
                  ... on ProjectV2ItemFieldSingleSelectValue {
                    name field { ... on ProjectV2SingleSelectField { id name } }
                  }
                  ... on ProjectV2ItemFieldNumberValue {
                    number field { ... on ProjectV2FieldCommon { id name } }
                  }
                  ... on ProjectV2ItemFieldTextValue {
                    text field { ... on ProjectV2FieldCommon { id name } }
                  }
                  ... on ProjectV2ItemFieldIterationValue {
                    iterationId title field { ... on ProjectV2IterationField { id name } }
                  }
                }
              }
            }
            pageInfo { hasNextPage endCursor }
          }
        }
      }
    }
    """
    ITEM_QUERY = """
    query($itemId: ID!) {
      node(id: $itemId) {
        ... on ProjectV2Item {
          id isArchived
          content {
            __typename
            ... on Issue { id number title state repository { nameWithOwner } }
            ... on PullRequest { id number title state repository { nameWithOwner } }
            ... on DraftIssue { title }
          }
          fieldValues(first: 100) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name field { ... on ProjectV2SingleSelectField { id name } }
              }
              ... on ProjectV2ItemFieldNumberValue {
                number field { ... on ProjectV2FieldCommon { id name } }
              }
              ... on ProjectV2ItemFieldTextValue {
                text field { ... on ProjectV2FieldCommon { id name } }
              }
              ... on ProjectV2ItemFieldIterationValue {
                iterationId title field { ... on ProjectV2IterationField { id name } }
              }
            }
          }
        }
      }
    }
    """
    UPDATE_ITERATION_FIELD = """
    mutation($fieldId: ID!, $configuration: ProjectV2IterationFieldConfigurationInput!) {
      updateProjectV2Field(input: {fieldId: $fieldId, iterationConfiguration: $configuration}) {
        projectV2Field { ... on ProjectV2IterationField { id } }
      }
    }
    """
    UPDATE_ITEM_ITERATION = """
    mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $iterationId: String!) {
      updateProjectV2ItemFieldValue(input: {
        projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
        value: {iterationId: $iterationId}
      }) { projectV2Item { id } }
    }
    """
    COMMENTS_QUERY = """
    query($owner: String!, $name: String!, $number: Int!, $after: String) {
      repository(owner: $owner, name: $name) {
        issue(number: $number) {
          comments(first: 100, after: $after) {
          nodes { id databaseId body createdAt author { login } }
            pageInfo { hasNextPage endCursor }
          }
        }
      }
    }
    """

    def __init__(self, api: GitHubAPI, repo: str, project_id: str,
                 record_issue: int = CUTOVER_RECORD_ISSUE):
        self.api = api
        self.repo = repo
        self.owner, self.name = repo.split("/", 1)
        self.project_id = project_id
        self.record_issue = record_issue
        self.project: dict[str, Any] = {}
        self.sprint_field: dict[str, Any] = {}
        self.status_field: dict[str, Any] = {}
        self.decision_field: dict[str, Any] = {}
        self.points_field: dict[str, Any] | None = None
        self.review_order_field: dict[str, Any] = {}
        self.default_duration = 0

    def load_configuration(self) -> list[Iteration]:
        self.project = self.api.graphql(
            self.PROJECT_QUERY, {"projectId": self.project_id}, project=True
        ).get("node") or {}
        if self.project.get("id") != self.project_id:
            raise GitHubAPIError("対象 Project が見つからないか、読み取り権限がない")
        fields = self.project.get("fields", {}).get("nodes", [])
        sprint_fields = [field for field in fields
                         if field.get("__typename") == "ProjectV2IterationField"
                         and str(field.get("name", "")).casefold() == SPRINT_FIELD_NAME.casefold()]
        status_fields = [field for field in fields
                         if field.get("__typename") == "ProjectV2SingleSelectField"
                         and field.get("name") == STATUS_FIELD_NAME]
        if len(sprint_fields) != 1 or len(status_fields) != 1:
            raise GitHubAPIError("Projectのsprint / Statusフィールドを一意に特定できない")
        self.sprint_field = sprint_fields[0]
        self.status_field = status_fields[0]
        decision_fields = [field for field in fields
                           if field.get("__typename") == "ProjectV2SingleSelectField"
                           and field.get("id") != self.status_field.get("id")
                           and DECISION_VALUES.issubset({option.get("name") for option in field.get("options", [])})]
        if len(decision_fields) > 1:
            named = [field for field in decision_fields
                     if str(field.get("name", "")).strip().casefold()
                     in {"decision", "judgment", "judgement", "判断", "判断状態"}]
            if len(named) == 1:
                decision_fields = named
        if len(decision_fields) != 1:
            raise GitHubAPIError("判断状態フィールドを一意に特定できない")
        self.decision_field = decision_fields[0]

        def normalized_field_name(field: dict[str, Any]) -> str:
            return str(field.get("name", "")).strip().casefold().replace("_", " ").replace("-", " ")

        point_fields = [field for field in fields
                        if normalized_field_name(field) in SP_FIELD_NAMES
                        and field.get("dataType") == "NUMBER"]
        if len(point_fields) > 1:
            exact = [field for field in point_fields if normalized_field_name(field) == "sp"]
            if len(exact) == 1:
                point_fields = exact
        if len(point_fields) != 1:
            raise GitHubAPIError("SPフィールドを一意に特定できない")
        self.points_field = point_fields[0]

        order_fields = [field for field in fields
                        if normalized_field_name(field) in REVIEW_ORDER_FIELD_NAMES]
        if len(order_fields) > 1:
            exact = [field for field in order_fields
                     if normalized_field_name(field) in {"review order", "レビュー順", "着手順"}]
            if len(exact) == 1:
                order_fields = exact
        if len(order_fields) != 1:
            raise GitHubAPIError("レビュー順フィールドを一意に特定できない")
        if order_fields[0].get("dataType") not in {"NUMBER", "TEXT", "SINGLE_SELECT"}:
            raise GitHubAPIError("レビュー順フィールドは数値、テキスト、または単一選択である必要がある")
        self.review_order_field = order_fields[0]
        configuration = self.sprint_field.get("configuration") or {}
        try:
            self.default_duration = int(configuration["duration"])
            raw_iterations = configuration.get("completedIterations", []) + configuration.get("iterations", [])
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubAPIError("Projectのsprint設定を読み取れない") from error
        if self.default_duration <= 0:
            raise GitHubAPIError("Projectのsprint既定期間が正でない")
        iterations = [parse_iteration(value) for value in raw_iterations]
        by_id = {item.id: item for item in iterations}
        if len(by_id) != len(iterations):
            raise RolloverBlocked("Projectのsprint設定に重複したイテレーションIDがある")
        by_title = {item.title: item for item in iterations}
        if len(by_title) != len(iterations):
            raise RolloverBlocked("Projectのsprint設定に重複したイテレーション名がある")
        return sorted(iterations, key=lambda item: (item.start, item.title))

    def project_items(self) -> list[dict[str, Any]]:
        cursor: str | None = None
        matching: list[dict[str, Any]] = []
        while True:
            result = self.api.graphql(
                self.ITEMS_QUERY, {"projectId": self.project_id, "after": cursor}, project=True
            ).get("node") or {}
            if result.get("id") != self.project_id:
                raise GitHubAPIError("Project項目の読み取りに失敗した")
            page = result.get("items", {})
            for raw in page.get("nodes", []):
                item = self.normalize_item(raw)
                if item.get("iteration_id"):
                    matching.append(item)
            info = page.get("pageInfo", {})
            if not info.get("hasNextPage"):
                return matching
            cursor = info.get("endCursor")
            if not cursor:
                raise GitHubAPIError("Project項目のページングカーソルがない")

    def normalize_item(self, raw: dict[str, Any]) -> dict[str, Any]:
        content = raw.get("content") or {}
        iteration_id: str | None = None
        status: str | None = None
        decision: str | None = None
        story_points: Any = None
        review_order: Any = None
        for value in raw.get("fieldValues", {}).get("nodes", []):
            field = value.get("field") or {}
            if field.get("id") == self.sprint_field.get("id"):
                iteration_id = value.get("iterationId")
            elif field.get("id") == self.status_field.get("id"):
                status = value.get("name")
            elif field.get("id") == self.decision_field.get("id"):
                decision = value.get("name")
            elif self.points_field and field.get("id") == self.points_field.get("id"):
                story_points = value.get("number")
            elif field.get("id") == self.review_order_field.get("id"):
                review_order = value.get("number", value.get("text", value.get("name")))
                if (self.review_order_field.get("dataType") == "SINGLE_SELECT"
                        and review_order is not None):
                    options = self.review_order_field.get("options", [])
                    review_order = next(
                        (index for index, option in enumerate(options)
                         if option.get("name") == review_order),
                        None,
                    )
        repository = (content.get("repository") or {}).get("nameWithOwner")
        return {
            "id": raw.get("id"),
            "archived": bool(raw.get("isArchived")),
            "content_type": content.get("__typename"),
            "number": int(content["number"]) if content.get("number") is not None else None,
            "title": content.get("title") or "(タイトルなし)",
            "state": content.get("state"),
            "repository": repository,
            "iteration_id": iteration_id,
            "iteration_title": next((value.get("title") for value in raw.get("fieldValues", {}).get("nodes", [])
                                      if (value.get("field") or {}).get("id") == self.sprint_field.get("id")), None),
            "status": status,
            "decision": decision,
            "story_points": story_points,
            "review_order": review_order,
        }

    def load_item(self, item_id: str) -> dict[str, Any]:
        raw = self.api.graphql(self.ITEM_QUERY, {"itemId": item_id}, project=True).get("node") or {}
        if not raw or raw.get("id") != item_id:
            raise GitHubAPIError(f"Project item {item_id} を再取得できない")
        return self.normalize_item(raw)

    def issue_comments(self) -> list[dict[str, Any]]:
        cursor: str | None = None
        comments: list[dict[str, Any]] = []
        while True:
            data = self.api.graphql(self.COMMENTS_QUERY, {
                "owner": self.owner, "name": self.name,
                "number": self.record_issue, "after": cursor,
            }).get("repository") or {}
            issue = data.get("issue") or {}
            if not issue:
                raise GitHubAPIError(f"切り替え記録先 Issue #{self.record_issue} が見つからない")
            page = issue.get("comments", {})
            comments.extend(page.get("nodes", []))
            info = page.get("pageInfo", {})
            if not info.get("hasNextPage"):
                return comments
            cursor = info.get("endCursor")
            if not cursor:
                raise GitHubAPIError("切り替え記録のページングカーソルがない")

    def update_iteration_configuration(self, source: Iteration, target: Iteration) -> Iteration:
        # Re-read just before replacing the full configuration so a concurrent
        # manual edit is not silently discarded.
        current = self.load_configuration()
        current_source = next((item for item in current if item.id == source.id), None)
        if current_source != source:
            raise RolloverBlocked(f"繰り越し元の設定が読み込み後に変わった: {source.title}")
        if target.start != current_source.end or target.duration != self.default_duration:
            raise RolloverBlocked(f"次イテレーションの期間が現在のProject設定と一致しない: {target.title}")
        existing_target = [item for item in current if item.title == target.title]
        if existing_target:
            if len(existing_target) != 1 or existing_target[0].start != target.start:
                raise RolloverBlocked(f"次イテレーション名が別の設定で使われている: {target.title}")
            return existing_target[0]
        desired = sorted([*current, target], key=lambda item: (item.start, item.title))
        start_date = desired[0].start.isoformat()
        values = [item.mutation_value() for item in desired]
        self.api.graphql(self.UPDATE_ITERATION_FIELD, {
            "fieldId": self.sprint_field["id"],
            "configuration": {
                "startDate": start_date,
                "duration": self.default_duration,
                "iterations": values,
            },
        }, project=True)
        refreshed = self.load_configuration()
        refreshed_by_id = {item.id: item for item in refreshed}
        changed = [item.id for item in current
                   if refreshed_by_id.get(item.id) != item]
        if changed:
            raise GitHubAPIError("イテレーション設定の更新後に既存設定が変わった: " + ", ".join(changed))
        matches = [item for item in refreshed if item.title == target.title and item.start == target.start]
        if len(matches) != 1:
            raise GitHubAPIError(f"追加したイテレーションを一意に読み戻せない: {target.title}")
        return matches[0]

    def append_target(self, iterations: list[Iteration], source: Iteration) -> tuple[list[Iteration], Iteration]:
        source_index = next((index for index, item in enumerate(iterations) if item.id == source.id), -1)
        if source_index < 0:
            raise RolloverBlocked(f"繰り越し元が現在の設定にない: {source.title}")
        if source_index < len(iterations) - 1:
            target = iterations[source_index + 1]
            validate_successor(source, target)
            return iterations, target
        title = next_iteration_title(source.title)
        if any(item.title == title for item in iterations):
            raise RolloverBlocked(f"次イテレーション名が既存項目と重複する: {title}")
        target = Iteration("pending", title, source.end, self.default_duration)
        if self.default_duration <= 0:
            raise GitHubAPIError("次イテレーションの既定期間が不正")
        refreshed_target = self.update_iteration_configuration(source, target)
        return self.load_configuration(), refreshed_target

    @staticmethod
    def transition_key(source_title: str, target_title: str) -> str:
        return f"{source_title}\0{target_title}"

    def completed_transitions(self, comments: list[dict[str, Any]]) -> set[str]:
        completed = {self.transition_key(*INITIAL_COMPLETED_TRANSITION)}
        for comment in comments:
            if not self.is_trusted_record(comment):
                continue
            marker = parse_record_marker(str(comment.get("body", "")))
            if marker and marker.get("state") == "complete":
                completed.add(self.transition_key(str(marker.get("source_title", "")),
                                                  str(marker.get("target_title", ""))))
        return completed

    def records_by_transition(self, comments: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        for comment in comments:
            if not self.is_trusted_record(comment):
                continue
            marker = parse_record_marker(str(comment.get("body", "")))
            if marker:
                key = self.transition_key(str(marker.get("source_title", "")),
                                          str(marker.get("target_title", "")))
                # Keep the latest state for a transition; comments are returned oldest first.
                records[key] = {"comment": comment, "marker": marker}
        return records

    @staticmethod
    def is_trusted_record(comment: dict[str, Any]) -> bool:
        login = str((comment.get("author") or {}).get("login", "")).casefold()
        return login in {"m0g3k0", "github-actions[bot]"}

    def due_transitions(self, iterations: list[Iteration], completed: set[str], today: date) -> list[tuple[Iteration, Iteration | None]]:
        transitions: list[tuple[Iteration, Iteration | None]] = []
        for index, source in enumerate(iterations):
            if source.end > today:
                continue
            target = iterations[index + 1] if index + 1 < len(iterations) else None
            target_title = target.title if target else next_iteration_title(source.title)
            if self.transition_key(source.title, target_title) in completed:
                continue
            transitions.append((source, target))
        return transitions

    def move_issue(self, item: dict[str, Any], allowed_iterations: set[str], target: Iteration,
                   before_update: Callable[[], None] | None = None) -> str:
        latest = self.load_item(str(item["id"]))
        label = f"#{item['number']}"
        if latest.get("content_type") != "Issue" or latest.get("repository", "").casefold() != self.repo.casefold():
            raise RolloverBlocked(f"{label}: 実行直前の再取得で対象Issueでないと分かった")
        if latest.get("archived"):
            raise RolloverBlocked(f"{label}: Project項目がアーカイブされている")
        current_iteration = latest.get("iteration_id")
        if current_iteration == target.id:
            return "already_moved"
        if current_iteration not in allowed_iterations:
            raise RolloverBlocked(
                f"{label}: 実行直前に所属先が変わっている（{latest.get('iteration_title') or current_iteration}）"
            )
        classification = classify_item(latest.get("state"), latest.get("status"))
        if classification == "keep":
            raise RolloverBlocked(f"{label}: 実行直前に完了状態へ変わったため、振り分けを再確認する")
        if classification == "conflict":
            raise RolloverBlocked(
                f"{label}: 実行直前にIssueの状態とStatusが矛盾（state={latest.get('state')}, "
                f"Status={latest.get('status') or '未設定'}）"
            )
        changed_fields = [field for field in ("status", "decision", "story_points", "review_order")
                          if latest.get(field) != item.get(field)]
        if changed_fields:
            raise RolloverBlocked(
                f"{label}: 実行直前に振り分けの根拠となる項目が変わった"
                f"（{', '.join(changed_fields)}）。最新状態で再確認する"
            )
        if before_update:
            before_update()
        self.api.graphql(self.UPDATE_ITEM_ITERATION, {
            "projectId": self.project_id,
            "itemId": item["id"],
            "fieldId": self.sprint_field["id"],
            "iterationId": target.id,
        }, project=True)
        readback = self.load_item(str(item["id"]))
        if readback.get("iteration_id") != target.id:
            raise GitHubAPIError(f"{label}: 付け替え後に所属先を読み戻せない")
        return "moved"

    @staticmethod
    def marker_body(marker: dict[str, Any]) -> str:
        compact = json.dumps(marker, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        return f"{MARKER_PREFIX}{compact} -->"

    def render_record(self, marker: dict[str, Any], lead: str | None = None) -> str:
        capacity_history = ", ".join(
            "{}={} SP".format(entry.get("sprint"), entry.get("consumed_sp"))
            for entry in marker.get("capacity_history", [])
        ) or "実績3回未満のため暫定値を使用"
        lines = [
            self.marker_body(marker),
            "## スプリント切り替え記録",
            "",
            f"- 切り替え: {marker['source_title']} → {marker['target_title']}",
            f"- 対象期間: {marker['source_start']}〜{marker['source_end_exclusive']}（終了日は含まない）",
            f"- 実行契機: {marker.get('trigger', '不明')}",
            f"- 実行日時: {marker.get('run_at', '不明')} UTC",
            f"- 状態: {marker['state']}",
        ]
        delay = int(marker.get("delay_days", 0))
        if delay:
            lines.append(f"- 遅延: 予定終了から{delay}日後に実行")
        lines.extend([
            f"- 旧スプリントに残した Closed・Done: {len(marker.get('kept', []))}件",
            f"- 実際に所属を変更したIssueの件数: {len(marker.get('moved', []))}件",
            f"- 実際に所属を変更したIssue: {', '.join('#' + str(number) for number in marker.get('moved', [])) or 'なし'}",
            f"- 実移動SP合計: {marker.get('moved_sp', '未集計')}",
            f"- 実移動IssueのSP未設定: {marker.get('unestimated', '未集計')}件",
            f"- 既存イテレーションID保持: {'確認済み' if marker.get('iteration_ids_preserved') else '未確認'}",
            f"- Project読み戻し: {'確認済み' if marker.get('readback') else '未完了'}",
        ])
        lines.extend([
            "",
            "### 消化SPと配置目安",
            "",
            f"- 消化対象: {marker.get('source_title')}（{marker.get('source_start')}〜{marker.get('source_end_exclusive')}）",
            f"- 消化SP: {marker.get('consumed_sp', '未集計')} SP（{marker.get('consumed_sp_count', '未集計')}件、SP未設定 {marker.get('consumed_sp_unestimated', '未集計')}件）",
            f"- 消化対象Issue: {', '.join('#' + str(number) for number in marker.get('consumed_sp_issue_numbers', [])) or 'なし'}",
            f"- 適用目安: {marker.get('capacity_sp', '未集計')} SP（{self.capacity_source_label(marker)}）",
            f"- 次に使う履歴: {capacity_history}",
        ])
        if marker.get("capacity_override_sp") is not None:
            lines.append(f"- 手動上書き: {marker['capacity_override_sp']} SP")
        distribution = marker.get("distribution") or {}
        lines.extend(["", "### 振り分け内訳", ""])
        for key, title in (("completed_remain", "完了済みとして旧スプリントに残す"),
                           ("next", f"次のスプリント（{marker.get('target_title')}）"),
                           ("provisional", f"仮置き（{marker.get('provisional_title')}）")):
            group = distribution.get(key) or {}
            issues = ', '.join('#' + str(number) for number in group.get('issues', [])) or 'なし'
            lines.append(
                f"- {title}: {group.get('count', '未集計')}件・{group.get('sp', '未集計')} SP "
                f"（SP未設定 {group.get('unestimated', '未集計')}件）; Issue: {issues}"
            )
        if marker.get("blockers"):
            lines.extend(["", "### 停止した項目", ""])
            lines.extend(f"- {blocker}" for blocker in marker["blockers"])
        if marker.get("error"):
            lines.extend(["", "### 実行時の問題", "", str(marker["error"])])
        if lead:
            lines.extend(["", lead])
        lines.extend([
            "",
            f"- 実行記録: [{marker.get('run_label', 'GitHub Actions run')}]({marker.get('run_url', '')})",
            "",
            "※ Status と判断状態は変更していない。Issueの状態を確認したうえで、スプリント所属だけを更新した。",
        ])
        return "\n".join(lines)

    @staticmethod
    def capacity_source_label(marker: dict[str, Any]) -> str:
        source = marker.get("capacity_source")
        if source == "manual_override":
            return "workflow_dispatchの手動上書き"
        if source == "moving_average_3":
            return "直近3回の消化SPの算術平均"
        return "消化SP実績が3回未満の暫定値"

    def create_record(self, marker: dict[str, Any]) -> dict[str, Any]:
        return self.api.rest("POST", f"/repos/{self.repo}/issues/{self.record_issue}/comments",
                             {"body": self.render_record(marker)})

    def update_record(self, comment_id: str, marker: dict[str, Any], lead: str | None = None) -> None:
        self.api.rest("PATCH", f"/repos/{self.repo}/issues/comments/{comment_id}",
                      {"body": self.render_record(marker, lead)})

    def summary(self, heading: str, lines: list[str]) -> None:
        message = "\n".join([f"## {heading}", "", *lines, ""])
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as output:
                output.write(message)
        print(message)

    def plan_for_transition(self, source: Iteration, target: Iteration, provisional: Iteration,
                            items: list[dict[str, Any]], now: datetime, trigger: str,
                            records: dict[str, dict[str, Any]],
                            capacity_override: Decimal | None = None,
                            marker_state: dict[str, Any] | None = None) -> dict[str, Any]:
        previous = marker_state or {}
        consumed = self.consumption_summary(source, items)
        if previous.get("source_title") == source.title and previous.get("consumed_sp") is not None:
            consumed = {key: previous.get(key, value) for key, value in consumed.items()}
        history = self.recent_capacity_history(records, source)
        capacity, capacity_source, recent = choose_capacity(history, capacity_override)
        base_capacity, _, _ = choose_capacity(history)
        if (previous.get("source_title") == source.title
                and previous.get("capacity_sp") is not None):
            prior_capacity = decimal_value(previous.get("capacity_sp"))
            capacity = prior_capacity if prior_capacity is not None else capacity
            capacity_source = str(previous.get("capacity_source") or capacity_source)
            recent = previous.get("capacity_history", recent)
            prior_base = decimal_value(previous.get("capacity_base_sp"))
            base_capacity = prior_base if prior_base is not None else base_capacity
            capacity_override = decimal_value(previous.get("capacity_override_sp"))
        input_snapshot = plan_input_snapshot(source.id, target, provisional, items)
        distribution_plan = plan_distribution(source.id, target, provisional, items, capacity, self.repo)
        prior_distribution = previous.get("distribution") or {}
        saved_plan_is_current = (
            previous.get("state") == "pending"
            and previous.get("capacity_sp") is not None
            and previous.get("provisional_title") is not None
            and "provisional" in prior_distribution
            and previous.get("plan_inputs") == input_snapshot
            and isinstance(previous.get("planned_items"), list)
            and all(isinstance(item, dict) and item.get("target_title")
                    for item in previous["planned_items"])
        )
        # A current-format saved plan is the retry contract. A pending marker
        # from the older single-destination implementation is recalculated.
        if saved_plan_is_current:
            saved_items = []
            for prior_item in previous["planned_items"]:
                saved = dict(prior_item)
                saved_items.append(saved)
            distribution_plan["planned_items"] = saved_items
            distribution_plan["planned"] = previous.get("planned", [])
            distribution_plan["distribution"] = previous.get("distribution", distribution_plan["distribution"])
        source_date = source.end
        marker = {
            "version": 1,
            "state": "pending",
            "source_id": source.id,
            "source_title": source.title,
            "source_start": source.start.isoformat(),
            "source_end_exclusive": source.end.isoformat(),
            "target_title": target.title,
            "target_start": target.start.isoformat(),
            "target_id": target.id if not target.id.startswith("pending") else None,
            "provisional_title": provisional.title,
            "provisional_start": provisional.start.isoformat(),
            "provisional_id": provisional.id if not provisional.id.startswith("pending") else None,
            "planned": distribution_plan["planned"],
            "planned_items": distribution_plan["planned_items"],
            "distribution": distribution_plan["distribution"],
            "plan_inputs": input_snapshot,
            "blockers": distribution_plan["blockers"],
            "moved": list(previous.get("moved", [])),
            "moved_assignments": list(previous.get("moved_assignments", [])),
            "in_flight": [],
            "kept": distribution_plan["distribution"]["completed_remain"]["issues"],
            "moved_sp": "未集計",
            "unestimated": "未集計",
            "capacity_sp": display_decimal(capacity),
            "capacity_base_sp": display_decimal(base_capacity),
            "capacity_source": capacity_source,
            "capacity_override_sp": display_decimal(capacity_override) if capacity_override is not None else None,
            "capacity_history": recent,
            **consumed,
            "iteration_ids_preserved": False,
            "readback": False,
            "trigger": trigger,
            "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "delay_days": max(0, (now.date() - source_date).days),
            "run_label": os.environ.get("GITHUB_RUN_ID", "ローカル実行"),
            "run_url": self.run_url(),
        }
        if previous:
            marker["comment_id"] = previous.get("comment_id")
            marker["moved"] = sorted(set(int(number) for number in marker["moved"])
                                     | set(int(number) for number in previous.get("moved", [])))
            marker["moved_assignments"] = list(previous.get("moved_assignments", marker["moved_assignments"]))
            if previous.get("target_id"):
                marker["target_id"] = previous["target_id"]
            if previous.get("provisional_id"):
                marker["provisional_id"] = previous["provisional_id"]
        prior_planned = {str(item.get("item_id")): item
                         for item in previous.get("planned_items", [])
                         if isinstance(item, dict) and item.get("item_id")}
        current_by_id = {str(item.get("id")): item for item in items if item.get("id")}
        unresolved_flights = {str(item_id) for item_id in previous.get("in_flight", [])}
        known_assignments = {str(item.get("item_id")) for item in marker["moved_assignments"]}
        for item_id in list(unresolved_flights):
            prior_item = prior_planned.get(item_id)
            current_item = current_by_id.get(item_id)
            if not prior_item or not current_item:
                continue
            prior_target_title = prior_item.get("target_title") or target.title
            if current_item.get("iteration_title") != prior_target_title:
                continue
            number = int(prior_item["number"])
            marker["moved"] = sorted(set(marker["moved"]) | {number})
            if item_id not in known_assignments:
                marker["moved_assignments"].append({
                    "item_id": item_id, "number": number,
                    "target_title": prior_target_title,
                })
            unresolved_flights.discard(item_id)
        marker["moved_assignments"].sort(key=lambda entry: int(entry["number"]))
        marker["in_flight"] = sorted(unresolved_flights)
        if previous.get("state") == "pending" and not saved_plan_is_current:
            prior_moved = {int(number) for number in previous.get("moved", [])}
            assigned_ids = {str(entry.get("item_id")) for entry in marker["moved_assignments"]}
            for item in distribution_plan["candidates"]:
                if (item.get("number") in prior_moved
                        and item.get("iteration_id") in {target.id, provisional.id}
                        and str(item.get("id")) not in assigned_ids):
                    marker["moved_assignments"].append({
                        "item_id": str(item["id"]),
                        "number": int(item["number"]),
                        "target_title": (target.title if item.get("iteration_id") == target.id
                                         else provisional.title),
                    })
            marker["moved_assignments"].sort(key=lambda entry: entry["number"])
        return marker

    @staticmethod
    def run_url() -> str:
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        return f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else ""

    def successor_window(self, iterations: list[Iteration], source: Iteration,
                         *, apply: bool) -> tuple[list[Iteration], Iteration, Iteration]:
        source_index = next((index for index, item in enumerate(iterations) if item.id == source.id), -1)
        if source_index < 0:
            raise RolloverBlocked(f"{source.title} のイテレーション設定が見つからない")
        current = list(iterations)
        predecessor = source
        successors: list[Iteration] = []
        for offset in (1, 2):
            existing_index = source_index + offset
            if existing_index < len(current):
                successor = current[existing_index]
                validate_successor(predecessor, successor)
            elif apply:
                current, successor = self.append_target(current, predecessor)
            else:
                successor = Iteration(
                    f"pending-{offset}", next_iteration_title(predecessor.title),
                    predecessor.end, self.default_duration,
                )
            successors.append(successor)
            predecessor = successor
        return current, successors[0], successors[1]

    @staticmethod
    def recent_capacity_history(records: dict[str, dict[str, Any]], source: Iteration) -> list[dict[str, Any]]:
        entries: list[tuple[str, str, dict[str, Any]]] = []
        for key, record in records.items():
            marker = record.get("marker") or {}
            if marker.get("state") != "complete" or marker.get("consumed_sp") is None:
                continue
            if marker.get("source_title") == source.title:
                continue
            end = str(marker.get("source_end_exclusive", ""))
            if not end or end >= source.end.isoformat():
                continue
            if decimal_value(marker.get("consumed_sp")) is None:
                continue
            entries.append((end, key, {
                "sprint": str(marker.get("source_title", "")),
                "consumed_sp": marker.get("consumed_sp"),
                "source_end_exclusive": end,
            }))
        entries.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in entries[-3:]]

    @staticmethod
    def consumption_summary(source: Iteration, items: list[dict[str, Any]]) -> dict[str, Any]:
        consumed = [item for item in items
                    if item.get("iteration_id") == source.id
                    and item.get("decision") in {"In review", "Done"}
                    and item.get("content_type") == "Issue"]
        summary = summarize_items(consumed)
        return {
            "consumed_sp": summary["sp"],
            "consumed_sp_issue_numbers": summary["issues"],
            "consumed_sp_count": summary["count"],
            "consumed_sp_unestimated": summary["unestimated"],
        }

    def apply_one(self, source: Iteration, target: Iteration, provisional: Iteration,
                  all_iterations: list[Iteration], marker: dict[str, Any],
                  comment_id: str | None, apply: bool, now: datetime) -> tuple[list[Iteration], dict[str, Any]]:
        items = self.project_items()
        capacity = decimal_value(marker.get("capacity_sp"))
        fresh_plan = plan_distribution(
            source.id, target, provisional, items,
            capacity if capacity is not None else DEFAULT_CAPACITY_SP, self.repo,
        )
        if fresh_plan["blockers"]:
            marker.update({"state": "blocked", "blockers": fresh_plan["blockers"],
                           "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")})
            if apply and comment_id:
                self.update_record(comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
            elif apply:
                created = self.create_record(marker)
                comment_id = str(created["id"])
                marker["comment_id"] = comment_id
                self.update_record(comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
            self.summary("スプリント切り替えを停止", fresh_plan["blockers"])
            raise RolloverBlocked("状態矛盾を検出したため切り替えを停止", fresh_plan["blockers"])
        if plan_input_snapshot(source.id, target, provisional, items) != marker.get("plan_inputs"):
            reason = "繰り越し計画の作成後に、Projectの割り当て根拠が変わった。最新状態で再計画する"
            if apply and comment_id:
                marker.update({"state": "pending", "error": reason})
                self.update_record(comment_id, marker, reason)
            self.summary("スプリント切り替えを停止", [reason])
            raise RolloverBlocked(reason)
        if not apply:
            distribution = marker.get("distribution") or fresh_plan["distribution"]
            self.summary("スプリント切り替えプレビュー", [
                f"- 繰り越し元: {source.title}（{source.start}〜{source.end}）",
                f"- 次のスプリント: {target.title}（{target.start}〜{target.end}）",
                f"- 仮置き: {provisional.title}（{provisional.start}〜{provisional.end}）",
                f"- 適用目安: {marker.get('capacity_sp')} SP",
                f"- 完了済みとして残す: {distribution['completed_remain']['count']}件",
                f"- 次へ: {distribution['next']['count']}件 / {distribution['next']['sp']} SP",
                f"- 仮置きへ: {distribution['provisional']['count']}件 / {distribution['provisional']['sp']} SP",
                "- プレビューのため、ProjectとIssue #52は変更していない。",
            ])
            return all_iterations, marker

        existing_record_id = comment_id
        if not existing_record_id:
            created = self.create_record(marker)
            existing_record_id = str(created["id"])
            marker["comment_id"] = existing_record_id
        else:
            self.update_record(existing_record_id, marker, "処理を再開した。")

        all_iterations, target, provisional = self.successor_window(all_iterations, source, apply=True)
        marker.update({
            "target_id": target.id,
            "provisional_id": provisional.id,
            "iteration_ids_preserved": True,
            "readback": True,
        })
        window_ids = {source.id, target.id, provisional.id}
        if marker.get("target_title") != target.title or marker.get("provisional_title") != provisional.title:
            raise RolloverBlocked("保存済みの振り分け先と現在のイテレーション設定が一致しない")
        self.update_record(existing_record_id, marker, "次のスプリントと仮置きを確認し、Issueの付け替えを開始した。")

        moved_assignments = {str(item.get("item_id")): item
                             for item in marker.get("moved_assignments", []) if item.get("item_id")}
        moved_numbers = set(int(number) for number in marker.get("moved", []))
        in_flight = {str(item_id) for item_id in marker.get("in_flight", [])}
        planned_items = marker.get("planned_items", [])
        for planned_item in planned_items:
            number = int(planned_item["number"])
            item_id = str(planned_item["item_id"])
            destination = target if planned_item.get("target_title") == target.title else provisional
            candidate = next((item for item in items if str(item.get("id")) == item_id), None)
            if candidate is None:
                raise RolloverBlocked(f"#{number}: Project一覧のページング結果から見つからない")

            def record_move_attempt() -> None:
                in_flight.add(item_id)
                marker["in_flight"] = sorted(in_flight)
                self.update_record(existing_record_id, marker)

            result = self.move_issue(candidate, window_ids, destination, before_update=record_move_attempt)
            # The marker records intent before mutation so a retry can distinguish
            # a lost API response from an item that was already in its destination.
            if result == "moved" or (result == "already_moved" and item_id in in_flight):
                moved_numbers.add(number)
                moved_assignments[item_id] = {
                    "item_id": item_id, "number": number, "target_title": destination.title,
                }
            if item_id in in_flight:
                in_flight.discard(item_id)
                marker["in_flight"] = sorted(in_flight)
                marker["moved"] = sorted(moved_numbers)
                marker["moved_assignments"] = sorted(moved_assignments.values(), key=lambda entry: entry["number"])
                marker["state"] = "pending"
                self.update_record(existing_record_id, marker)

        final_items = self.project_items()
        if plan_input_snapshot(source.id, target, provisional, final_items) != marker.get("plan_inputs"):
            reason = "付け替え中に振り分けの根拠が変わったため、切り替え完了にしなかった。最新状態で再計画する"
            marker.update({
                "state": "blocked",
                "blockers": [reason],
                "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            })
            self.update_record(existing_record_id, marker, reason)
            self.summary("スプリント切り替えを停止", [reason])
            raise RolloverBlocked(reason, [reason])
        final_plan = plan_distribution(
            source.id, target, provisional, final_items,
            capacity if capacity is not None else DEFAULT_CAPACITY_SP, self.repo,
        )
        if final_plan["blockers"] or final_plan["planned_items"]:
            blockers = list(final_plan["blockers"])
            if final_plan["planned_items"]:
                numbers = sorted({int(item["number"]) for item in final_plan["planned_items"]})
                blockers.append(
                    "最終照合で計画先と実際の所属が一致しないIssueがある: "
                    + ", ".join(f"#{number}" for number in numbers)
                )
            marker.update({
                "state": "blocked",
                "blockers": blockers,
                "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            })
            self.update_record(existing_record_id, marker, "最終照合で不一致を検出したため、切り替え完了にしなかった。")
            self.summary("スプリント切り替えを停止", blockers)
            raise RolloverBlocked("最終照合で切り替え計画との不一致を検出した", blockers)
        source_completed = [item for item in final_items
                            if item.get("iteration_id") == source.id
                            and item.get("content_type") == "Issue"
                            and item.get("repository", "").casefold() == self.repo.casefold()
                            and classify_item(item.get("state"), item.get("status")) == "keep"]
        next_items = [item for item in final_items
                      if item.get("iteration_id") == target.id
                      and item.get("content_type") == "Issue"
                      and item.get("repository", "").casefold() == self.repo.casefold()
                      and classify_item(item.get("state"), item.get("status")) == "move"]
        provisional_items = [item for item in final_items
                             if item.get("iteration_id") == provisional.id
                             and item.get("content_type") == "Issue"
                             and item.get("repository", "").casefold() == self.repo.casefold()
                             and classify_item(item.get("state"), item.get("status")) == "move"]
        source_left = [item for item in final_items if item.get("iteration_id") == source.id
                       and item.get("content_type") == "Issue"
                       and item.get("repository", "").casefold() == self.repo.casefold()
                       and classify_item(item.get("state"), item.get("status")) == "move"]
        if source_left:
            numbers = sorted(int(item["number"]) for item in source_left)
            raise GitHubAPIError("付け替え後も旧スプリントに未完了Issueが残っている: "
                                 + ", ".join(f"#{number}" for number in numbers))
        marker.update({
            "state": "complete",
            "moved": sorted(moved_numbers),
            "moved_assignments": sorted(moved_assignments.values(), key=lambda entry: entry["number"]),
            "kept": sorted(int(item["number"]) for item in source_completed if item.get("number") is not None),
            "distribution": final_plan["distribution"],
            "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "target_id": target.id,
            "provisional_id": provisional.id,
            "iteration_ids_preserved": True,
            "readback": True,
        })
        moved_items = [item for item in final_items if str(item.get("id")) in moved_assignments]
        moved_summary = summarize_items(moved_items)
        marker["moved_sp"] = moved_summary["sp"]
        marker["unestimated"] = moved_summary["unestimated"]
        marker["in_flight"] = []
        self.update_record(existing_record_id, marker, "切り替えを完了した。")
        self.summary("スプリント切り替え完了", [
            f"- {source.title} → {target.title}（仮置き {provisional.title}）",
            f"- 適用目安: {marker['capacity_sp']} SP / 消化実績: {marker['consumed_sp']} SP",
            f"- 次へ: {marker['distribution']['next']['count']}件 / {marker['distribution']['next']['sp']} SP",
            f"- 仮置きへ: {marker['distribution']['provisional']['count']}件 / {marker['distribution']['provisional']['sp']} SP",
            f"- 実際に所属を変更したIssue: {', '.join('#' + str(number) for number in marker['moved']) or 'なし'}",
            f"- 記録: Issue #{self.record_issue} のコメント",
        ])
        return all_iterations, marker

    def run(self, *, apply: bool, now: datetime | None = None, trigger: str = "",
            capacity_override: Decimal | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        iterations = self.load_configuration()
        if len(iterations) < 1:
            raise RolloverBlocked("Projectにイテレーションがない")
        comments = self.issue_comments()
        records = self.records_by_transition(comments)
        completed = self.completed_transitions(comments)
        processed_any = False
        while True:
            iterations = self.load_configuration()
            transitions = self.due_transitions(iterations, completed, now.date())
            if not transitions:
                if not processed_any:
                    self.summary("スプリント切り替えなし", ["- 終了日を過ぎた未処理のイテレーションはない。"])
                return
            source, _existing_target = transitions[0]
            iterations, target, provisional = self.successor_window(iterations, source, apply=False)
            key = self.transition_key(source.title, target.title)
            previous = records.get(key)
            previous_marker = previous.get("marker") if previous else None
            previous_comment_id = str(previous["comment"].get("databaseId") or "") if previous else None
            if previous_marker and previous_marker.get("state") == "complete":
                completed.add(key)
                continue
            current_items = self.project_items()
            marker = self.plan_for_transition(source, target, provisional, current_items, now, trigger,
                                              records, capacity_override, previous_marker)
            capacity = decimal_value(marker.get("capacity_sp"))
            blockers = plan_distribution(source.id, target, provisional, current_items,
                                         capacity if capacity is not None else DEFAULT_CAPACITY_SP,
                                         self.repo)["blockers"]
            if blockers:
                marker.update({"state": "blocked", "blockers": blockers})
                if apply:
                    if previous_comment_id:
                        self.update_record(previous_comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
                    else:
                        created = self.create_record(marker)
                        previous_comment_id = str(created["id"])
                        marker["comment_id"] = previous_comment_id
                        self.update_record(previous_comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
                self.summary("スプリント切り替えを停止", blockers)
                raise RolloverBlocked("状態矛盾を検出したため切り替えを停止", blockers)
            if not apply:
                self.apply_one(source, target, provisional, iterations, marker, previous_comment_id, False, now)
                return
            iterations, marker = self.apply_one(source, target, provisional, iterations, marker,
                                                previous_comment_id, True, now)
            key = self.transition_key(source.title, target.title)
            completed.add(key)
            comments = self.issue_comments()
            records = self.records_by_transition(comments)
            processed_any = True


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Reconcile expired Project sprints.")
    parser.add_argument("--apply", action="store_true", help="Apply the rollover; otherwise preview only")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    repo_token = os.environ.get("GITHUB_TOKEN", "")
    project_token = os.environ.get("PROJECTS_PAT", "")
    project_id = os.environ.get("BOARD_PROJECT_ID", "")
    if not repo or "/" not in repo:
        print("GITHUB_REPOSITORY is missing or invalid", file=sys.stderr)
        return 2
    if not repo_token or not project_token or not project_id:
        print("GITHUB_TOKEN, PROJECTS_PAT, BOARD_PROJECT_ID が必要", file=sys.stderr)
        return 2
    try:
        api = GitHubAPI(repo_token, project_token)
        automation = SprintRollover(api, repo, project_id,
                                    int(os.environ.get("SPRINT_CUTOVER_RECORD_ISSUE", CUTOVER_RECORD_ISSUE)))
        event_name = os.environ.get("GITHUB_EVENT_NAME", "unknown")
        capacity_override = capacity_override_for_event(
            event_name, os.environ.get("SPRINT_CAPACITY_OVERRIDE")
        )
        payload_path = os.environ.get("GITHUB_EVENT_PATH", "")
        action = ""
        if payload_path:
            with open(payload_path, encoding="utf-8") as source:
                payload = json.load(source)
            action = str(payload.get("action", ""))
        trigger = f"{event_name}{':' + action if action else ''}"
        automation.run(apply=args.apply, trigger=trigger, capacity_override=capacity_override)
        return 0
    except RolloverBlocked as error:
        if error.blockers:
            for blocker in error.blockers:
                print(f"BLOCKED: {blocker}", file=sys.stderr)
        else:
            print(f"BLOCKED: {error}", file=sys.stderr)
        return 1
    except (GitHubAPIError, OSError, ValueError, KeyError) as error:
        print(f"Sprint rollover failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

