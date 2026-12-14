#!/usr/bin/env python3
"""Reconcile an expired Project iteration and carry its unfinished Issues forward."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from board_lifecycle import GitHubAPI, GitHubAPIError


SPRINT_FIELD_NAME = "sprint"
STATUS_FIELD_NAME = "Status"
CUTOVER_RECORD_ISSUE = 52
INITIAL_COMPLETED_TRANSITION = ("ITM-001", "ITM-002")
MARKER_PREFIX = "<!-- sprint-rollover:v1 "
MARKER_RE = re.compile(r"<!-- sprint-rollover:v1 (\{[^\n]*\}) -->")
ITERATION_TITLE_RE = re.compile(r"^(.*?)(\d+)$")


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
        if self.id != "pending":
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
              ... on ProjectV2SingleSelectField { id name options { id name } }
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
        for value in raw.get("fieldValues", {}).get("nodes", []):
            field = value.get("field") or {}
            if field.get("id") == self.sprint_field.get("id"):
                iteration_id = value.get("iterationId")
            elif field.get("id") == self.status_field.get("id"):
                status = value.get("name")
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

    def classify_transition(self, source: Iteration, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        to_keep: list[dict[str, Any]] = []
        to_move: list[dict[str, Any]] = []
        blockers: list[str] = []
        for item in items:
            if item.get("iteration_id") != source.id:
                continue
            label = f"#{item['number']}" if item.get("number") is not None else item.get("title", "Project項目")
            if item.get("content_type") != "Issue":
                blockers.append(f"{label}: Issue以外のProject項目（{item.get('content_type') or '内容なし'}）が旧スプリントにある")
                continue
            if str(item.get("repository") or "").casefold() != self.repo.casefold():
                blockers.append(f"{label}: 対象リポジトリ外のIssueが旧スプリントにある（{item.get('repository') or '不明'}）")
                continue
            classification = classify_item(item.get("state"), item.get("status"))
            if classification == "keep":
                to_keep.append(item)
            elif classification == "move":
                if item.get("archived"):
                    blockers.append(f"{label}: Open・Done以外だがProject項目がアーカイブ済みで付け替えられない")
                else:
                    to_move.append(item)
            else:
                blockers.append(f"{label}: Issueの状態とStatusが矛盾（state={item.get('state')}, Status={item.get('status') or '未設定'}）")
        return to_keep, to_move, blockers

    def move_issue(self, item: dict[str, Any], source: Iteration, target: Iteration,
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
        if current_iteration != source.id:
            raise RolloverBlocked(
                f"{label}: 実行直前に所属先が変わっている（{latest.get('iteration_title') or current_iteration}）"
            )
        classification = classify_item(latest.get("state"), latest.get("status"))
        if classification == "keep":
            return "kept"
        if classification == "conflict":
            raise RolloverBlocked(
                f"{label}: 実行直前にIssueの状態とStatusが矛盾（state={latest.get('state')}, "
                f"Status={latest.get('status') or '未設定'}）"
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
            f"- 実際に所属を変更した Open・Done以外: {len(marker.get('moved', []))}件",
            f"- 移動したIssue: {', '.join('#' + str(number) for number in marker.get('moved', [])) or 'なし'}",
            f"- SP合計: {marker.get('moved_sp', '未集計')}",
            f"- SP未設定: {marker.get('unestimated', '未集計')}件",
            f"- 既存イテレーションID保持: {'確認済み' if marker.get('iteration_ids_preserved') else '未確認'}",
            f"- Project読み戻し: {'確認済み' if marker.get('readback') else '未完了'}",
        ])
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

    def plan_for_transition(self, source: Iteration, target: Iteration,
                            items: list[dict[str, Any]], now: datetime,
                            trigger: str, marker_state: dict[str, Any] | None = None) -> dict[str, Any]:
        kept, to_move, blockers = self.classify_transition(source, items)
        planned_numbers = sorted({int(item["number"]) for item in to_move})
        planned_items = [{"item_id": str(item["id"]), "number": int(item["number"])}
                         for item in to_move if item.get("number") is not None]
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
            "target_id": target.id if target.id != "pending" else None,
            "planned": planned_numbers,
            "planned_items": planned_items,
            "moved": list((marker_state or {}).get("moved", [])),
            "in_flight": list((marker_state or {}).get("in_flight", [])),
            "kept": sorted(int(item["number"]) for item in kept if item.get("number") is not None),
            "moved_sp": "未集計",
            "unestimated": "未集計",
            "iteration_ids_preserved": False,
            "readback": False,
            "trigger": trigger,
            "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "delay_days": max(0, (now.date() - source_date).days),
            "run_label": os.environ.get("GITHUB_RUN_ID", "ローカル実行"),
            "run_url": self.run_url(),
        }
        if marker_state:
            marker["comment_id"] = marker_state.get("comment_id")
            marker["moved"] = sorted(set(marker["moved"]) | set(marker_state.get("moved", [])))
            marker["in_flight"] = sorted(set(marker["in_flight"]) | set(marker_state.get("in_flight", [])))
            # Preserve the original point-in-time list through retries.
            marker["planned"] = sorted(set(marker_state.get("planned", [])) | set(planned_numbers))
            marker["kept"] = sorted(set(marker_state.get("kept", [])) | set(marker["kept"]))
            prior_items = {str(item["item_id"]): item
                           for item in marker_state.get("planned_items", [])
                           if item.get("item_id") and item.get("number") is not None}
            prior_items.update({item["item_id"]: item for item in planned_items})
            marker["planned_items"] = sorted(prior_items.values(),
                                              key=lambda item: (item["number"], item["item_id"]))
        marker["moved_sp"], marker["unestimated"] = self.issue_points_summary(to_move)
        return marker

    def issue_points_summary(self, items: list[dict[str, Any]]) -> tuple[int, int]:
        numbers = [item["number"] for item in items if item.get("number") is not None]
        if not numbers:
            return 0, 0
        points_by_number = self.issue_points(numbers)
        known = [value for value in points_by_number.values() if value is not None]
        return sum(known), sum(1 for value in points_by_number.values() if value is None)

    def issue_points(self, numbers: list[int]) -> dict[int, int | None]:
        # SP is custom project data, so resolve the matching field by name and read
        # it from the same Project item snapshot. Missing or non-numeric SP remains
        # explicitly unestimated in the cutover record.
        query = """
        query($projectId: ID!, $after: String) {
          node(id: $projectId) {
            ... on ProjectV2 {
              id
              items(first: 100, after: $after) {
                nodes {
                  content { ... on Issue { number repository { nameWithOwner } } }
                  fieldValues(first: 100) {
                    nodes {
                      ... on ProjectV2ItemFieldNumberValue {
                        number field { ... on ProjectV2FieldCommon { id name } }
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
        values: dict[int, int | None] = {}
        pending = set(numbers)
        cursor: str | None = None
        while pending:
            result = self.api.graphql(query, {"projectId": self.project_id, "after": cursor}, project=True).get("node") or {}
            page = result.get("items", {})
            for raw in page.get("nodes", []):
                content = raw.get("content") or {}
                if (content.get("number") not in pending
                        or str((content.get("repository") or {}).get("nameWithOwner", "")).casefold() != self.repo.casefold()):
                    continue
                point_value: int | None = None
                for field_value in raw.get("fieldValues", {}).get("nodes", []):
                    field = field_value.get("field") or {}
                    if field.get("name", "").strip().casefold() in {"sp", "story points", "story point", "ストーリーポイント"}:
                        raw_number = field_value.get("number")
                        try:
                            point_value = int(raw_number) if raw_number is not None and float(raw_number).is_integer() else None
                        except (ValueError, TypeError):
                            point_value = None
                        break
                number = int(content["number"])
                values[number] = point_value
                pending.discard(number)
            info = page.get("pageInfo", {})
            if not info.get("hasNextPage"):
                break
            cursor = info.get("endCursor")
            if not cursor:
                raise GitHubAPIError("SP取得のページングカーソルがない")
        for number in pending:
            values[number] = None
        return values

    @staticmethod
    def run_url() -> str:
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        return f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else ""

    def transition_target(self, iterations: list[Iteration], source: Iteration,
                          target: Iteration | None) -> tuple[list[Iteration], Iteration]:
        if target is not None:
            validate_successor(source, target)
            return iterations, target
        latest = iterations[-1]
        if source.id != latest.id:
            raise RolloverBlocked(f"{source.title} の次イテレーションが設定にない")
        target_title = next_iteration_title(source.title)
        target_spec = Iteration("pending", target_title, source.end, self.default_duration)
        return iterations, target_spec

    def apply_one(self, source: Iteration, target: Iteration, all_iterations: list[Iteration],
                  marker: dict[str, Any], comment_id: str | None,
                  apply: bool, now: datetime) -> tuple[list[Iteration], dict[str, Any]]:
        items = self.project_items()
        kept, to_move, blockers = self.classify_transition(source, items)
        if blockers:
            marker.update({"state": "blocked", "blockers": blockers,
                           "kept": sorted(int(item["number"]) for item in kept if item.get("number") is not None),
                           "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")})
            if apply and comment_id:
                self.update_record(comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
            elif apply:
                created = self.create_record(marker)
                comment_id = str(created["id"])
                marker["comment_id"] = comment_id
                self.update_record(comment_id, marker, "状態矛盾を検出したため、Project変更前に停止した。")
            self.summary("スプリント切り替えを停止", blockers)
            raise RolloverBlocked("状態矛盾を検出したため切り替えを停止", blockers)
        if not apply:
            lines = [
                f"- 繰り越し元: {source.title}（{source.start}〜{source.end}）",
                f"- 次のイテレーション: {target.title}（{target.start}〜{target.end}）",
                f"- Closed・Doneで残す: {len(kept)}件",
                f"- Open・Done以外で移す予定: {', '.join('#' + str(item['number']) for item in to_move) or 'なし'}",
                "- プレビューのため、ProjectとIssue #52は変更していない。",
            ]
            self.summary("スプリント切り替えプレビュー", lines)
            return all_iterations, marker

        existing_record_id = comment_id
        if not existing_record_id:
            created = self.create_record(marker)
            existing_record_id = str(created["id"])
            marker["comment_id"] = existing_record_id
        else:
            self.update_record(existing_record_id, marker, "処理を再開した。")

        if target.id == "pending":
            all_iterations, target = self.append_target(all_iterations, source)
            marker["target_id"] = target.id
            marker["iteration_ids_preserved"] = True
            marker["readback"] = True
            self.update_record(existing_record_id, marker, "次イテレーションを作成し、既存IDと追加結果を読み戻した。")
        else:
            # Confirm the configured target is still present before moving items.
            latest_iterations = self.load_configuration()
            if not any(item.id == target.id for item in latest_iterations):
                raise GitHubAPIError(f"次イテレーション {target.title} が設定から消えている")
            all_iterations = latest_iterations
            marker["target_id"] = target.id
            marker["iteration_ids_preserved"] = True
            marker["readback"] = True

        planned_items = {str(item["item_id"]): item for item in marker.get("planned_items", [])}
        planned_items.update({str(item["id"]): {"item_id": str(item["id"]), "number": int(item["number"])}
                              for item in to_move if item.get("number") is not None})
        planned_items = sorted(planned_items.values(), key=lambda item: (item["number"], item["item_id"]))
        planned = sorted({int(item["number"]) for item in planned_items})
        marker["planned"] = planned
        marker["planned_items"] = planned_items
        marker["kept"] = sorted(set(marker.get("kept", [])) | {int(item["number"]) for item in kept if item.get("number") is not None})
        # Recompute from the complete planned set so retry records include all items.
        point_values = self.issue_points(planned)
        marker["moved_sp"] = sum(value for value in point_values.values() if value is not None)
        marker["unestimated"] = sum(value is None for value in point_values.values())
        self.update_record(existing_record_id, marker, "Issueの付け替えを開始した。")

        moved: set[int] = set(int(n) for n in marker.get("moved", []))
        in_flight: set[str] = {str(item_id) for item_id in marker.get("in_flight", [])}
        for planned_item in planned_items:
            number = planned_item["number"]
            item_id = str(planned_item["item_id"])
            candidate = next((item for item in items if str(item.get("id")) == item_id), None)
            if candidate is None:
                raise RolloverBlocked(f"#{number}: Project一覧のページング結果から見つからない")

            def record_move_attempt() -> None:
                in_flight.add(item_id)
                marker["in_flight"] = sorted(in_flight)
                self.update_record(existing_record_id, marker)

            result = self.move_issue(candidate, source, target, before_update=record_move_attempt)
            # Persist intent before the API mutation. If the response is lost and a
            # retry sees the item at the target, in_flight distinguishes that
            # partial success from an item that was already there before this run.
            if result == "moved" or (result == "already_moved" and item_id in in_flight):
                moved.add(number)
                marker["moved"] = sorted(moved)
            if item_id in in_flight:
                in_flight.discard(item_id)
                marker["in_flight"] = sorted(in_flight)
                marker["moved"] = sorted(moved)
                marker["state"] = "pending"
                self.update_record(existing_record_id, marker)
            elif result == "kept":
                marker["kept"] = sorted(set(marker.get("kept", [])) | {number})

        marker.update({"state": "complete", "moved": sorted(moved),
                       "run_at": now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                       "target_id": target.id, "iteration_ids_preserved": True, "readback": True})
        marker["moved_sp"], marker["unestimated"] = self.issue_points_summary(
            [{"number": number} for number in marker["moved"]]
        )
        self.update_record(existing_record_id, marker, "切り替えを完了した。")
        self.summary("スプリント切り替え完了", [
            f"- {source.title} → {target.title}",
            f"- Closed・Doneで旧スプリントに残した: {len(marker['kept'])}件",
            f"- 実際に所属を変更したIssue: {', '.join('#' + str(number) for number in marker['moved']) or 'なし'}",
            f"- SP合計: {marker['moved_sp']}、未設定: {marker['unestimated']}件",
            f"- 記録: Issue #{self.record_issue} のコメント",
        ])
        return all_iterations, marker

    def run(self, *, apply: bool, now: datetime | None = None, trigger: str = "") -> None:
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
            source, existing_target = transitions[0]
            if existing_target is None:
                target_title = next_iteration_title(source.title)
                target = Iteration("pending", target_title, source.end, self.default_duration)
            else:
                target = existing_target
            validate_successor(source, target)
            key = self.transition_key(source.title, target.title)
            previous = records.get(key)
            previous_marker = previous.get("marker") if previous else None
            previous_comment_id = str(previous["comment"].get("databaseId") or "") if previous else None
            if previous_marker and previous_marker.get("state") == "complete":
                completed.add(key)
                continue
            current_items = self.project_items()
            _, move_items, blockers = self.classify_transition(source, current_items)
            if blockers:
                marker = self.plan_for_transition(source, target, current_items, now, trigger, previous_marker)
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
            marker = self.plan_for_transition(source, target, current_items, now, trigger, previous_marker)
            if not apply:
                self.apply_one(source, target, iterations, marker, previous_comment_id, False, now)
                return
            iterations, marker = self.apply_one(source, target, iterations, marker,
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
        payload_path = os.environ.get("GITHUB_EVENT_PATH", "")
        action = ""
        if payload_path:
            with open(payload_path, encoding="utf-8") as source:
                payload = json.load(source)
            action = str(payload.get("action", ""))
        trigger = f"{event_name}{':' + action if action else ''}"
        automation.run(apply=args.apply, trigger=trigger)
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

