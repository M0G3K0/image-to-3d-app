#!/usr/bin/env python3
"""Synchronize Issue lifecycle fields with the repository's GitHub Project."""

from __future__ import annotations

import json
import hashlib
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


API_URL = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
GRAPHQL_URL = f"{API_URL}/graphql"
DEFAULT_PROJECT_ID = "PVT_kwHOCch3Ac4BuKcB"
DEFAULT_PO_LOGIN = "M0G3K0"
STATUS_FIELD = "Status"
# Internal field key; the Project's display name is resolved from its schema.
DECISION_FIELD = "Decision"
INVENTORY_LABEL = "inventory-check"
INVENTORY_INITIAL_BASELINE = datetime(2026, 12, 6, 9, 18, 19, tzinfo=timezone.utc)
INVENTORY_ISSUE_THRESHOLD = 10
INVENTORY_AGE_THRESHOLD = timedelta(days=7)
OPENING_APPROVAL_MARKER = re.compile(r"(?m)^\s*(?:[-*+]\s*)?PO確認不要(?:\s*[：:].*)?\s*$")
PARENT_CASCADE_MARKER = re.compile(
    r"<!-- board-lifecycle:parent-cascade:v1 parent=(\d+) "
    r"parent_closed_at=(\S+) child_closed_at=(\S+) -->"
)
PARENT_CASCADE_PHASE_MARKER = re.compile(
    r"<!-- board-lifecycle:parent-cascade:(started|complete):v1 "
    r"parent=(\d+) parent_closed_at=(\S+) -->"
)
PARENT_CASCADE_PENDING_MARKER = re.compile(
    r"<!-- board-lifecycle:parent-cascade-pending:v1 parent=(\d+) "
    r"parent_closed_at=(\S+) after=(\S+) -->"
)
PARENT_CASCADE_INVALIDATION_MARKER = re.compile(
    r"<!-- board-lifecycle:parent-cascade-invalidated:v1 issue=(\d+) event=(\S+) -->"
)
PARENT_REOPEN_MARKER = re.compile(
    r"<!-- board-lifecycle:parent-reopen:v1 parent=(\d+) "
    r"parent_closed_at=(\S+) state=(pending|complete) -->"
)
GITHUB_ACTIONS_BOT_LOGIN = "github-actions[bot]"
TASK_LINE = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+(.+)$")
ISSUE_URL_REFERENCE = re.compile(r"https?://github\.com/([^/\s]+)/([^/\s]+)/issues/(\d+)")
ISSUE_REPO_SHORT_REFERENCE = re.compile(r"(?<![A-Za-z0-9/])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)\b")
ISSUE_SHORT_REFERENCE = re.compile(r"(?<![A-Za-z0-9/])#(\d+)\b")


class GitHubAPIError(RuntimeError):
    pass


class GitHubAPI:
    def __init__(self, repo_token: str, project_token: str, api_url: str = API_URL):
        self.repo_token = repo_token
        self.project_token = project_token
        self.api_url = api_url.rstrip("/")
        self.graphql_url = f"{self.api_url}/graphql"

    def request(self, method: str, path: str, token: str, body: Any = None) -> Any:
        url = path if path.startswith("https://") else f"{self.api_url}{path}"
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "issue-board-lifecycle-workflow",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            message = ""
            try:
                message = json.loads(error.read().decode("utf-8")).get("message", "")
            except (ValueError, AttributeError):
                pass
            if error.code == 404:
                raise NotFound(path) from None
            raise GitHubAPIError(f"GitHub API {method} {path} returned {error.code}: {message}") from None
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as error:
            raise GitHubAPIError(f"GitHub API returned invalid JSON for {method} {path}") from error

    def rest(self, method: str, path: str, body: Any = None) -> Any:
        return self.request(method, path, self.repo_token, body)

    def graphql(self, query: str, variables: dict[str, Any], project: bool = False) -> dict[str, Any]:
        result = self.request("POST", self.graphql_url, self.project_token if project else self.repo_token,
                              {"query": query, "variables": variables})
        if result.get("errors"):
            messages = "; ".join(str(error.get("message", "GraphQL error")) for error in result["errors"])
            raise GitHubAPIError(f"GitHub GraphQL request failed: {messages}")
        return result.get("data", {})


class NotFound(GitHubAPIError):
    pass


@dataclass(frozen=True, order=True)
class IssueReference:
    repository: str
    number: int

    def __post_init__(self) -> None:
        # GitHub repository names are case-insensitive; canonicalize before set membership.
        object.__setattr__(self, "repository", self.repository.casefold())


@dataclass(frozen=True)
class FieldDefinition:
    id: str
    name: str
    options: dict[str, str]


def is_explicit_no_po_review(text: str, author_login: str, po_login: str) -> bool:
    """Only accept the explicit phrase from the configured PO account."""
    return author_login.casefold() == po_login.casefold() and bool(OPENING_APPROVAL_MARKER.search(text or ""))


def close_blockers(decision: str | None, open_pull_requests: list[int]) -> list[str]:
    blockers = []
    if decision != "Done":
        blockers.append(f"判断状態がDone以外（{decision or '未設定'}）")
    if open_pull_requests:
        blockers.append("未マージの紐づきPR: " + ", ".join(f"#{number}" for number in open_pull_requests))
    return blockers


def cascade_close_blockers(decision: str | None, open_pull_requests: list[int]) -> list[str]:
    """Keep the established parent-close preflight; Todo children are completed by their parent."""
    blockers = []
    if decision == "In review":
        blockers.append("子Issueの判断状態がIn review")
    if open_pull_requests:
        blockers.append("子Issueの未マージ紐づきPR: " + ", ".join(f"#{number}" for number in open_pull_requests))
    return blockers


def completion_conditions(decision: str | None, child_statuses: list[str | None],
                          open_pull_requests: list[int]) -> bool:
    return decision == "Done" and all(status == "Done" for status in child_statuses) and not open_pull_requests


def parse_issue_references(text: str, repo: str | None = None) -> set[int]:
    found = {int(match.group(1)) for match in ISSUE_SHORT_REFERENCE.finditer(text or "")}
    for match in ISSUE_URL_REFERENCE.finditer(text or ""):
        if repo is None or f"{match.group(1)}/{match.group(2)}".casefold() == repo.casefold():
            found.add(int(match.group(3)))
    return found


def parse_task_issue_references(body: str, default_repo: str) -> set[IssueReference]:
    """Keep repository identity for every Issue referenced by a task-list item."""
    found: set[IssueReference] = set()
    for line in (body or "").splitlines():
        task = TASK_LINE.match(line)
        if not task:
            continue
        content = task.group(1)
        found.update(IssueReference(f"{match.group(1)}/{match.group(2)}", int(match.group(3)))
                     for match in ISSUE_URL_REFERENCE.finditer(content))
        found.update(IssueReference(match.group(1), int(match.group(2)))
                     for match in ISSUE_REPO_SHORT_REFERENCE.finditer(content))
        found.update(IssueReference(default_repo, int(match.group(1)))
                     for match in ISSUE_SHORT_REFERENCE.finditer(content))
    return found


def parse_task_issue_numbers(body: str, repo: str | None = None) -> set[int]:
    """Return only same-repository Issue numbers from task-list items."""
    if not repo:
        return {reference.number for reference in parse_task_issue_references(body, "")}
    return {reference.number for reference in parse_task_issue_references(body, repo)
            if reference.repository.casefold() == repo.casefold()}


def issue_reference_from_api_record(issue: dict[str, Any]) -> IssueReference:
    """Extract an Issue's repository identity instead of inferring it from its number."""
    repository = issue.get("repository")
    if isinstance(repository, dict):
        full_name = repository.get("full_name") or repository.get("nameWithOwner")
        if full_name:
            return IssueReference(str(full_name), int(issue["number"]))
    elif isinstance(repository, str) and repository:
        return IssueReference(repository, int(issue["number"]))

    for key in ("repository_url", "html_url"):
        value = issue.get(key)
        if not value:
            continue
        path = urllib.parse.urlparse(str(value)).path.strip("/").split("/")
        if key == "repository_url" and len(path) >= 3 and path[0] == "repos":
            return IssueReference(f"{path[1]}/{path[2]}", int(issue["number"]))
        if key == "html_url" and len(path) >= 4 and path[2] in {"issues", "pull"}:
            return IssueReference(f"{path[0]}/{path[1]}", int(issue["number"]))
    raise GitHubAPIError(f"Issue #{issue.get('number', '?')} のリポジトリを特定できない")


def should_update(current: str | None, desired: str) -> bool:
    """An idempotency guard: Project edits from this workflow become no-ops."""
    return current != desired


def parse_github_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def has_issue_label(issue: dict[str, Any], label_name: str) -> bool:
    return any((label.get("name") if isinstance(label, dict) else label) == label_name
               for label in issue.get("labels", []))


def is_inventory_tracker(issue: dict[str, Any]) -> bool:
    return issue.get("pull_request") is None and has_issue_label(issue, INVENTORY_LABEL)


def is_countable_inventory_issue(issue: dict[str, Any], baseline: datetime) -> bool:
    return (issue.get("pull_request") is None
            and not is_inventory_tracker(issue)
            and parse_github_datetime(issue["created_at"]) > baseline)


def latest_completed_inventory_baseline(
    tracking_issues: list[dict[str, Any]],
    initial_baseline: datetime = INVENTORY_INITIAL_BASELINE,
) -> datetime:
    completed = [
        parse_github_datetime(issue["closed_at"])
        for issue in tracking_issues
        if is_inventory_tracker(issue)
        and issue.get("state") == "closed"
        and issue.get("state_reason") == "completed"
        and issue.get("closed_at")
    ]
    return max(completed, default=initial_baseline)


def inventory_trigger_reason(issue_count: int, baseline: datetime, now: datetime) -> str | None:
    if issue_count >= INVENTORY_ISSUE_THRESHOLD:
        return f"基準点以降の新規Issueが{INVENTORY_ISSUE_THRESHOLD}件以上"
    if issue_count >= 1 and now - baseline >= INVENTORY_AGE_THRESHOLD:
        return "基準点から7日以上が経過し、未点検の新規Issueが1件以上"
    return None


class BoardLifecycle:
    PROJECT_QUERY = """
    query($projectId: ID!) {
      node(id: $projectId) {
        ... on ProjectV2 {
          id
          fields(first: 100) {
            nodes {
              ... on ProjectV2FieldCommon { id name dataType }
              ... on ProjectV2SingleSelectField { id name options { id name } }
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
          items(first: 100, after: $after) {
            nodes {
              id
              content {
                __typename
                ... on Issue { id number repository { nameWithOwner } }
                ... on PullRequest { id number repository { nameWithOwner } }
              }
              fieldValues(first: 100) {
                nodes {
                  ... on ProjectV2ItemFieldSingleSelectValue {
                    name optionId field { ... on ProjectV2SingleSelectField { id name } }
                  }
                  ... on ProjectV2ItemFieldIterationValue {
                    title iterationId field { ... on ProjectV2IterationField { id name } }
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
          id
          project { id }
          content {
            __typename
            ... on Issue { id number repository { nameWithOwner } }
            ... on PullRequest { id number repository { nameWithOwner } }
          }
          fieldValues(first: 100) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name optionId field { ... on ProjectV2SingleSelectField { id name } }
              }
              ... on ProjectV2ItemFieldIterationValue {
                title iterationId field { ... on ProjectV2IterationField { id name } }
              }
            }
          }
        }
      }
    }
    """
    ADD_ITEM = """
    mutation($projectId: ID!, $contentId: ID!) {
      addProjectV2ItemById(input: {projectId: $projectId, contentId: $contentId}) { item { id } }
    }
    """
    UPDATE_FIELD = """
    mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
      updateProjectV2ItemFieldValue(input: {
        projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
        value: {singleSelectOptionId: $optionId}
      }) { projectV2Item { id } }
    }
    """
    PR_LINKS_QUERY = """
    query($owner: String!, $name: String!, $number: Int!) {
      repository(owner: $owner, name: $name) {
        pullRequest(number: $number) {
          closingIssuesReferences(first: 100) {
            nodes { number repository { nameWithOwner } }
          }
        }
      }
    }
    """

    def __init__(self, api: GitHubAPI, repo: str, project_id: str = DEFAULT_PROJECT_ID,
                 po_login: str = DEFAULT_PO_LOGIN):
        self.api = api
        self.repo = repo
        self.owner, self.name = repo.split("/", 1)
        self.project_id = project_id
        self.po_login = po_login
        self._field_definitions: dict[str, FieldDefinition] | None = None
        self._field_key_by_id: dict[str, str] = {}
        self._item_id_by_issue_node: dict[str, str] = {}
        self._item_values_by_id: dict[str, tuple[dict[str, str], dict[str, Any]]] = {}
        self._item_id_by_issue_number: dict[int, str] = {}
        self._parent_issues_by_child: dict[int, set[IssueReference]] = {}
        self._child_issues_by_parent: dict[int, set[IssueReference]] = {}
        self._close_guard_merged_at: datetime | None = None

    def path(self, suffix: str) -> str:
        return f"/repos/{self.repo}/{suffix.lstrip('/')}"

    def project_fields(self) -> dict[str, FieldDefinition]:
        if self._field_definitions is None:
            data = self.api.graphql(self.PROJECT_QUERY, {"projectId": self.project_id}, project=True)
            project = data.get("node")
            if not project:
                raise GitHubAPIError(f"Project {self.project_id} が見つからないか、読み取り権限がない")
            actual_fields: list[FieldDefinition] = []
            for field in project.get("fields", {}).get("nodes", []):
                name = field.get("name")
                if name:
                    actual_fields.append(FieldDefinition(
                        id=field["id"], name=name,
                        options={option["name"]: option["id"] for option in field.get("options", [])},
                    ))

            status_candidates = [field for field in actual_fields if field.name == STATUS_FIELD]
            if len(status_candidates) != 1:
                raise GitHubAPIError("Projectに必要なフィールドがないか一意でない: Status")
            status = status_candidates[0]
            decision_options = {"Todo", "In review", "Done"}
            decision_candidates = [field for field in actual_fields
                                   if field.id != status.id and decision_options.issubset(field.options)]
            if len(decision_candidates) > 1:
                known_names = {"decision", "judgment", "judgement", "判断状態", "判断"}
                named_candidates = [field for field in decision_candidates
                                    if field.name.strip().casefold() in known_names]
                if len(named_candidates) == 1:
                    decision_candidates = named_candidates
            if len(decision_candidates) != 1:
                candidate_names = ", ".join(field.name for field in decision_candidates) or "なし"
                raise GitHubAPIError(
                    "判断状態フィールドを一意に特定できない。選択肢Todo / In review / Doneを持つ "
                    f"Projectフィールドが必要: 候補={candidate_names}"
                )
            decision = decision_candidates[0]
            definitions = {STATUS_FIELD: status, DECISION_FIELD: decision}
            for field_name, option_names in ((STATUS_FIELD, ("Todo", "Done")),
                                             (DECISION_FIELD, ("Todo", "In review", "Done"))):
                missing_options = [option for option in option_names if option not in definitions[field_name].options]
                if missing_options:
                    raise GitHubAPIError(f"Projectの{field_name}に必要な選択肢がない: " + ", ".join(missing_options))
            self._field_definitions = definitions
            self._field_key_by_id = {field.id: key for key, field in definitions.items()}
        return self._field_definitions

    def get_issue(self, number: int) -> dict[str, Any]:
        return self.api.rest("GET", self.path(f"issues/{number}"))

    def get_comments(self, number: int) -> list[dict[str, Any]]:
        return self.api.rest("GET", self.path(f"issues/{number}/comments?per_page=100&direction=asc"))

    def get_all_comments(self, number: int) -> list[dict[str, Any]]:
        comments: list[dict[str, Any]] = []
        page = 1
        while True:
            query = urllib.parse.urlencode({"per_page": 100, "direction": "asc", "page": page})
            current = self.api.rest("GET", self.path(f"issues/{number}/comments?{query}"))
            comments.extend(current)
            if len(current) < 100:
                return comments
            page += 1

    def close_guard_merged_at(self) -> datetime:
        """Resolve the rule's exact activation boundary from this PR's GitHub merge time."""
        if self._close_guard_merged_at is not None:
            return self._close_guard_merged_at
        pr_number = os.environ.get("BOARD_CLOSE_GUARD_PR_NUMBER", "").strip()
        if not pr_number.isdigit() or int(pr_number) < 1:
            raise GitHubAPIError("BOARD_CLOSE_GUARD_PR_NUMBER が未設定または不正")
        pr = self.api.rest("GET", self.path(f"pulls/{int(pr_number)}"))
        merged_at = pr.get("merged_at")
        if not pr.get("merged") or not merged_at:
            raise GitHubAPIError(f"クローズ条件変更PR #{pr_number} のマージ時刻を取得できない")
        self._close_guard_merged_at = parse_github_datetime(merged_at)
        return self._close_guard_merged_at

    def is_pre_cutover_closed_issue(self, issue: dict[str, Any]) -> bool:
        if issue.get("state") != "closed":
            return False
        closed_at = issue.get("closed_at")
        if not closed_at:
            raise GitHubAPIError(f"Issue #{issue.get('number')} のclosed_atがない")
        return parse_github_datetime(closed_at) < self.close_guard_merged_at()

    def issue_project_item(self, issue_node_id: str) -> str | None:
        cached = self._item_id_by_issue_node.get(issue_node_id)
        if cached:
            return cached
        cursor = None
        while True:
            page = self.api.graphql(self.ITEMS_QUERY, {"projectId": self.project_id, "after": cursor}, project=True)
            project = page.get("node")
            if not project:
                raise GitHubAPIError(f"Project {self.project_id} が見つからない")
            items = project.get("items", {})
            for item in items.get("nodes", []):
                content = item.get("content") or {}
                if (content.get("id") == issue_node_id and content.get("repository", {}).get("nameWithOwner") == self.repo):
                    self._cache_project_item(item)
                    return item["id"]
            info = items.get("pageInfo", {})
            if not info.get("hasNextPage"):
                return None
            cursor = info["endCursor"]

    def ensure_item(self, issue: dict[str, Any]) -> str:
        item_id = self.issue_project_item(issue["node_id"])
        if item_id:
            return item_id
        try:
            result = self.api.graphql(self.ADD_ITEM,
                                      {"projectId": self.project_id, "contentId": issue["node_id"]}, project=True)
            return result["addProjectV2ItemById"]["item"]["id"]
        except GitHubAPIError:
            # Auto-add may race this workflow. Read after failure and accept only an exact match.
            item_id = self.issue_project_item(issue["node_id"])
            if item_id:
                return item_id
            raise

    def item_values(self, item_id: str) -> tuple[dict[str, str], dict[str, Any]]:
        cached = self._item_values_by_id.get(item_id)
        if cached:
            return cached
        return self.refresh_item_values(item_id)

    def refresh_item_values(self, item_id: str) -> tuple[dict[str, str], dict[str, Any]]:
        """Read current values instead of trusting a possibly stale Project scan."""
        result = self.api.graphql(self.ITEM_QUERY, {"itemId": item_id}, project=True).get("node")
        if not result:
            raise GitHubAPIError(f"Project item {item_id} が見つからない")
        if result.get("project", {}).get("id") != self.project_id:
            raise GitHubAPIError("対象と異なるProject itemを受け取った")
        return self._cache_project_item(result)

    def _cache_project_item(self, item: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
        definitions = self.project_fields()
        field_key_by_name = {field.name: key for key, field in definitions.items()}
        values: dict[str, str] = {}
        for value in item.get("fieldValues", {}).get("nodes", []):
            field = value.get("field") or {}
            field_name = self._field_key_by_id.get(field.get("id")) or field_key_by_name.get(field.get("name"))
            current = value.get("name") or value.get("title")
            if field_name and current:
                values[field_name] = current
        content = item.get("content") or {}
        item_id = item["id"]
        self._item_values_by_id[item_id] = (values, content)
        if content.get("id"):
            self._item_id_by_issue_node[content["id"]] = item_id
        if content.get("number") and content.get("repository", {}).get("nameWithOwner", "").casefold() == self.repo.casefold():
            self._item_id_by_issue_number[int(content["number"])] = item_id
        return values, content

    def project_issue_items(self) -> list[dict[str, Any]]:
        """Load Project Issue items once for scheduled completion synchronization."""
        cursor = None
        matching: list[dict[str, Any]] = []
        while True:
            page = self.api.graphql(self.ITEMS_QUERY, {"projectId": self.project_id, "after": cursor}, project=True)
            project = page.get("node")
            if not project:
                raise GitHubAPIError(f"Project {self.project_id} が見つからない")
            items = project.get("items", {})
            for item in items.get("nodes", []):
                content = item.get("content") or {}
                if (content.get("__typename") == "Issue" and content.get("number")
                        and content.get("repository", {}).get("nameWithOwner", "").casefold() == self.repo.casefold()):
                    values, _ = self._cache_project_item(item)
                    matching.append({"id": item["id"], "number": int(content["number"]), "values": values})
            info = items.get("pageInfo", {})
            if not info.get("hasNextPage"):
                return matching
            cursor = info["endCursor"]

    def set_field(self, issue: dict[str, Any], field_name: str, option_name: str) -> bool:
        item_id = self.ensure_item(issue)
        definitions = self.project_fields()
        field = definitions[field_name]
        option_id = field.options.get(option_name)
        if not option_id:
            raise GitHubAPIError(f"Projectの{field_name}に選択肢 {option_name} がない")
        values, _ = self.refresh_item_values(item_id)
        if not should_update(values.get(field_name), option_name):
            print(f"No-op: Issue #{issue['number']} の{field_name}は既に{option_name}")
            return False
        self.api.graphql(self.UPDATE_FIELD,
                         {"projectId": self.project_id, "itemId": item_id,
                          "fieldId": field.id, "optionId": option_id}, project=True)
        cached = self._item_values_by_id.get(item_id)
        if cached:
            cached[0][field_name] = option_name
        print(f"Updated: Issue #{issue['number']} の{field_name}を{option_name}へ")
        return True

    def read_field(self, number: int, field_name: str) -> str | None:
        item_id = self._item_id_by_issue_number.get(number)
        if item_id and item_id in self._item_values_by_id:
            return self._item_values_by_id[item_id][0].get(field_name)
        issue = self.get_issue(number)
        item_id = self.ensure_item(issue)
        values, _ = self.item_values(item_id)
        return values.get(field_name)

    def set_issue_state(self, number: int, state: str) -> None:
        body: dict[str, Any] = {"state": state}
        if state == "closed":
            body["state_reason"] = "completed"
        self.api.rest("PATCH", self.path(f"issues/{number}"), body)

    def post_guard_comment(self, number: int, blocker_key: str, message: str) -> None:
        marker = f"<!-- board-lifecycle:close-guard:{number}:{blocker_key} -->"
        comments = self.get_comments(number)
        if any(marker in comment.get("body", "") for comment in comments):
            return
        self.api.rest("POST", self.path(f"issues/{number}/comments"), {"body": f"{marker}\n{message}"})

    def linked_pull_requests(self, number: int) -> list[int]:
        found: set[int] = set()
        page = 1
        while True:
            query = urllib.parse.urlencode({"per_page": 100, "page": page})
            timeline = self.api.rest("GET", self.path(f"issues/{number}/timeline?{query}"))
            for event in timeline:
                if event.get("event") != "cross-referenced":
                    continue
                source = event.get("source", {}).get("issue", {})
                source_repo = source.get("repository", {}).get("full_name")
                if source.get("pull_request") and source_repo and source_repo.casefold() == self.repo.casefold():
                    found.add(int(source["number"]))
            if len(timeline) < 100:
                break
            page += 1
        return sorted(found)

    def open_linked_pull_requests(self, number: int) -> list[int]:
        open_prs = []
        for pr_number in self.linked_pull_requests(number):
            pr = self.api.rest("GET", self.path(f"pulls/{pr_number}"))
            if pr.get("state") == "open" and not pr.get("merged"):
                open_prs.append(pr_number)
        return open_prs

    def child_issues(self, number: int) -> set[IssueReference]:
        cached = self._child_issues_by_parent.get(number)
        if cached is not None:
            return set(cached)
        issue = self.get_issue(number)
        children = parse_task_issue_references(issue.get("body", ""), self.repo)
        page = 1
        while True:
            query = urllib.parse.urlencode({"per_page": 100, "page": page})
            try:
                sub_issues = self.api.rest("GET", self.path(f"issues/{number}/sub_issues?{query}"))
            except NotFound:
                break
            for child in sub_issues:
                if child.get("pull_request") is None and child.get("number"):
                    children.add(issue_reference_from_api_record(child))
            if len(sub_issues) < 100:
                break
            page += 1
        children.discard(IssueReference(self.repo, number))
        self._child_issues_by_parent[number] = children
        return children

    def parent_issues(self, child_number: int) -> set[IssueReference]:
        cached = self._parent_issues_by_child.get(child_number)
        if cached is not None:
            return set(cached)
        parents: set[IssueReference] = set()
        try:
            parent = self.api.rest("GET", self.path(f"issues/{child_number}/parent"))
            if parent.get("number"):
                parents.add(issue_reference_from_api_record(parent))
        except NotFound:
            pass
        # GitHub task lists can express parentage without the sub-issue API.
        page = 1
        while True:
            query = urllib.parse.urlencode({"state": "all", "per_page": 100, "page": page})
            issues = self.api.rest("GET", self.path(f"issues?{query}"))
            for candidate in issues:
                if candidate.get("pull_request") is None and candidate.get("number") != child_number:
                    child_ref = IssueReference(self.repo, child_number)
                    if child_ref in parse_task_issue_references(candidate.get("body", ""), self.repo):
                        parents.add(IssueReference(self.repo, int(candidate["number"])))
            if len(issues) < 100:
                break
            page += 1
        self._parent_issues_by_child[child_number] = parents
        return set(parents)

    def is_descendant_of(self, child_number: int, ancestor_number: int) -> bool:
        seen = {child_number}
        pending = list(self.parent_issues(child_number))
        ancestor = IssueReference(self.repo, ancestor_number)
        while pending:
            parent = pending.pop()
            if parent == ancestor:
                return True
            if parent.repository.casefold() != self.repo.casefold() or parent.number in seen:
                continue
            seen.add(parent.number)
            pending.extend(self.parent_issues(parent.number))
        return False

    def descendants(self, root_number: int) -> list[int]:
        ordered: list[int] = []
        seen = {root_number}
        pending = [root_number]
        while pending:
            parent = pending.pop(0)
            for child in sorted(self.child_issues(parent)):
                if child.repository.casefold() != self.repo.casefold():
                    continue
                if child.number not in seen:
                    seen.add(child.number)
                    ordered.append(child.number)
                    pending.append(child.number)
        return ordered

    def apply_reopen_reset(self, number: int, event_at: str | None = None) -> None:
        issue = self.get_issue(number)
        self.post_parent_cascade_invalidation_marker(
            number, event_at or issue.get("closed_at") or issue.get("updated_at")
        )
        self.set_issue_state(number, "open")
        # Any reopening invalidates both earlier completion and PO decision.
        self.set_field(issue, DECISION_FIELD, "Todo")
        # Reset Decision first: an intermediate Project edit must not observe the
        # old Done value and set Status back to Done before the second write lands.
        self.set_field(issue, STATUS_FIELD, "Todo")
        print(f"Reopened Issue #{number}; Status / Decision をTodoへ戻した。Sprintは維持")

    @staticmethod
    def timestamp_text(value: str) -> str:
        return parse_github_datetime(value).isoformat().replace("+00:00", "Z")

    def parent_cascade_marker(self, parent_number: int, parent_closed_at: str,
                              child_closed_at: str) -> str:
        return (
            "<!-- board-lifecycle:parent-cascade:v1 "
            f"parent={parent_number} parent_closed_at={self.timestamp_text(parent_closed_at)} "
            f"child_closed_at={self.timestamp_text(child_closed_at)} -->"
        )

    def latest_parent_cascade_invalidation_event(self, issue_number: int) -> str:
        events = []
        for comment in self.get_all_comments(issue_number):
            if comment.get("user", {}).get("login") != GITHUB_ACTIONS_BOT_LOGIN:
                continue
            match = PARENT_CASCADE_INVALIDATION_MARKER.search(comment.get("body", ""))
            if not match or int(match.group(1)) != issue_number:
                continue
            events.append(parse_github_datetime(match.group(2)))
        if not events:
            return "none"
        return self.timestamp_text(max(events).isoformat())

    def parent_cascade_pending_marker(self, parent_number: int, parent_closed_at: str,
                                     after: str) -> str:
        return (
            "<!-- board-lifecycle:parent-cascade-pending:v1 "
            f"parent={parent_number} parent_closed_at={self.timestamp_text(parent_closed_at)} "
            f"after={after} -->"
        )

    def post_parent_cascade_pending_marker(self, child_number: int, parent_number: int,
                                           parent_closed_at: str) -> None:
        latest_invalidation = self.latest_parent_cascade_invalidation_event(child_number)
        marker = self.parent_cascade_pending_marker(parent_number, parent_closed_at, latest_invalidation)
        if any(
            comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and marker in comment.get("body", "")
            for comment in self.get_all_comments(child_number)
        ):
            return
        self.api.rest("POST", self.path(f"issues/{child_number}/comments"), {
            "body": f"{marker}\n親Issue #{parent_number} の一括クローズ処理で、この子Issueを閉じる予定の記録。"
        })

    def post_parent_cascade_invalidation_marker(self, number: int, event_at: str | None) -> None:
        event_time = event_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        marker = (
            f"<!-- board-lifecycle:parent-cascade-invalidated:v1 issue={number} "
            f"event={self.timestamp_text(event_time)} -->"
        )
        if any(
            comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and marker in comment.get("body", "")
            for comment in self.get_all_comments(number)
        ):
            return
        self.api.rest("POST", self.path(f"issues/{number}/comments"), {
            "body": f"{marker}\n再オープンにより、以前の親Issueによるクローズ承認を無効化した記録。"
        })

    def find_parent_reopen_comment(self, parent_number: int,
                                   parent_closed_at: str) -> tuple[dict[str, Any] | None, str | None]:
        closed_at = parse_github_datetime(parent_closed_at)
        for comment in self.get_all_comments(parent_number):
            if comment.get("user", {}).get("login") != GITHUB_ACTIONS_BOT_LOGIN:
                continue
            match = PARENT_REOPEN_MARKER.search(comment.get("body", ""))
            if (match and int(match.group(1)) == parent_number
                    and parse_github_datetime(match.group(2)) == closed_at):
                return comment, match.group(3)
        return None, None

    def parent_reopen_comment_body(self, parent_number: int, parent_closed_at: str,
                                   reason: str, open_children: list[int], trigger: str,
                                   state: str = "pending") -> str:
        if state not in {"pending", "complete"}:
            raise ValueError(f"Unknown parent reopen state: {state}")
        timestamp = self.timestamp_text(parent_closed_at)
        reopen_marker = (
            f"<!-- board-lifecycle:parent-reopen:v1 parent={parent_number} "
            f"parent_closed_at={timestamp} state={state} -->"
        )
        invalidation_marker = (
            f"<!-- board-lifecycle:parent-cascade-invalidated:v1 issue={parent_number} "
            f"event={timestamp} -->"
        )
        action = "完了した" if state == "complete" else "開始した"
        children = ", ".join(f"#{number}" for number in sorted(set(open_children))) or "なし"
        return (
            f"{reopen_marker}\n{invalidation_marker}\n"
            f"閉じた親に開いている子Issueが残っているため、親Issue #{parent_number} を再オープンし、"
            f"Statusと判断状態をTodoへ戻す処理を{action}。\n"
            f"理由: {reason}\n"
            f"開いている子Issue: {children}\n"
            f"契機: {trigger}"
        )

    def post_parent_reopen_comment(self, parent_number: int, body: str) -> dict[str, Any]:
        return self.api.rest("POST", self.path(f"issues/{parent_number}/comments"), {"body": body})

    def update_parent_reopen_comment(self, comment_id: int, body: str) -> None:
        self.api.rest("PATCH", self.path(f"issues/comments/{comment_id}"), {"body": body})

    def ensure_parent_reopen_comment(self, parent_number: int, parent_closed_at: str,
                                     reason: str, open_children: list[int],
                                     trigger: str) -> dict[str, Any]:
        comment, state = self.find_parent_reopen_comment(parent_number, parent_closed_at)
        if comment is not None:
            if state == "complete":
                pending_body = self.parent_reopen_comment_body(
                    parent_number, parent_closed_at, reason, open_children, trigger, "pending"
                )
                self.update_parent_reopen_comment(int(comment["id"]), pending_body)
                return {**comment, "body": pending_body}
            return comment
        body = self.parent_reopen_comment_body(
            parent_number, parent_closed_at, reason, open_children, trigger
        )
        return self.post_parent_reopen_comment(parent_number, body)

    def complete_parent_reopen(self, parent_number: int, parent_closed_at: str,
                                comment: dict[str, Any]) -> None:
        parent = self.get_issue(parent_number)
        # Set fields while the parent is still closed. If either write fails,
        # the next scan still sees the mismatch and retries the same comment.
        self.set_field(parent, DECISION_FIELD, "Todo")
        self.set_field(parent, STATUS_FIELD, "Todo")
        if parent.get("state") == "closed":
            self.set_issue_state(parent_number, "open")

        match = PARENT_REOPEN_MARKER.search(comment.get("body", ""))
        if match and match.group(3) != "complete":
            reason_match = re.search(r"(?m)^理由: (.*)$", comment.get("body", ""))
            children_match = re.search(r"(?m)^開いている子Issue: (.*)$", comment.get("body", ""))
            trigger_match = re.search(r"(?m)^契機: (.*)$", comment.get("body", ""))
            open_children = (
                [int(number) for number in re.findall(r"#(\d+)", children_match.group(1))]
                if children_match else []
            )
            completed_body = self.parent_reopen_comment_body(
                parent_number,
                parent_closed_at,
                reason_match.group(1) if reason_match else "閉じた親に開いた子Issueが残っているため",
                open_children,
                trigger_match.group(1) if trigger_match else "親子関係の照合",
                "complete",
            )
            self.update_parent_reopen_comment(int(comment["id"]), completed_body)
        print(f"Parent Issue #{parent_number} reopened; Status / Decision をTodoへ戻した")

    def open_descendants(self, parent_number: int) -> list[int]:
        return [number for number in self.descendants(parent_number)
                if self.get_issue(number).get("state") == "open"]

    def recover_pending_parent_reopens(self, issue_numbers: list[int]) -> None:
        for number in issue_numbers:
            issue = self.get_issue(number)
            if issue.get("state") != "open":
                continue
            pending: list[tuple[datetime, dict[str, Any]]] = []
            for comment in self.get_all_comments(number):
                if comment.get("user", {}).get("login") != GITHUB_ACTIONS_BOT_LOGIN:
                    continue
                match = PARENT_REOPEN_MARKER.search(comment.get("body", ""))
                if match and int(match.group(1)) == number and match.group(3) == "pending":
                    pending.append((parse_github_datetime(match.group(2)), comment))
            if pending:
                closed_at, comment = max(pending, key=lambda entry: entry[0])
                self.complete_parent_reopen(number, self.timestamp_text(closed_at.isoformat()), comment)

    def reconcile_parent_child_integrity(
        self,
        issue_numbers: list[int],
        trigger: str,
        reasons: dict[int, str] | None = None,
        validate_closed_parents_before_reopen: bool = False,
    ) -> int:
        """Reopen closed parents with open children, evaluating lower levels first.

        Full Project scans enable close validation here as well: an issue can be
        closed after the scan's first close-validation pass has already visited it.
        """
        roots = set(issue_numbers)
        children_by_parent: dict[int, set[int]] = {}
        pending = list(roots)
        scanned: set[int] = set()
        # Include descendants even when they are not Project items. A relation
        # added through GitHub's sub-issue UI is discovered by the next scan.
        while pending:
            parent_number = pending.pop()
            if parent_number in scanned:
                continue
            scanned.add(parent_number)
            local_children = {
                child.number for child in self.child_issues(parent_number)
                if child.repository.casefold() == self.repo.casefold()
            }
            children_by_parent[parent_number] = local_children
            pending.extend(local_children - scanned)

        numbers = set(scanned)
        possible_parents = sorted(number for number, children in children_by_parent.items() if children)
        self.recover_pending_parent_reopens(possible_parents)

        depth_cache: dict[int, int] = {}

        def depth(number: int, visiting: set[int]) -> int:
            if number in depth_cache:
                return depth_cache[number]
            if number in visiting:
                # A malformed cycle cannot have a valid bottom-up order. The
                # fixed-point pass below still makes each closed node open.
                return 0
            descendants = children_by_parent.get(number, set()) & numbers
            value = max((depth(child, visiting | {number}) + 1 for child in descendants), default=0)
            depth_cache[number] = value
            return value

        # In an acyclic parent tree, each descendant has strictly fewer
        # descendants than its ancestor, so ascending depth processes leaves
        # before their parents regardless of Issue number.
        order = sorted(numbers, key=lambda number: (depth(number, set()), number))
        reopened_count = 0
        for _ in range(len(order) + 1):
            changed = False
            for parent_number in order:
                parent = self.get_issue(parent_number)
                if parent.get("state") != "closed":
                    continue
                open_children = [
                    child_number for child_number in sorted(children_by_parent.get(parent_number, set()))
                    if self.get_issue(child_number).get("state") == "open"
                ]
                if not open_children:
                    continue
                if validate_closed_parents_before_reopen:
                    # A close may arrive while the Project scan is in progress,
                    # after this parent passed the first close-validation phase.
                    # Re-read and route the latest close through its normal guard
                    # and cascade before repairing any remaining mismatch.
                    self.handle_closed(parent_number, trigger=trigger)
                    parent = self.get_issue(parent_number)
                    if parent.get("state") != "closed":
                        continue
                    open_children = [
                        child_number for child_number in sorted(
                            children_by_parent.get(parent_number, set())
                        )
                        if self.get_issue(child_number).get("state") == "open"
                    ]
                    if not open_children:
                        continue
                parent_closed_at = parent.get("closed_at")
                if not parent_closed_at:
                    raise GitHubAPIError(f"親Issue #{parent_number} のclosed_atがない")
                comment = self.ensure_parent_reopen_comment(
                    parent_number,
                    parent_closed_at,
                    (reasons or {}).get(
                        parent_number,
                        "クローズ後の照合で、開いている子Issueが親Issueに紐づいていることを確認した",
                    ),
                    open_children,
                    trigger,
                )
                self.complete_parent_reopen(parent_number, parent_closed_at, comment)
                reopened_count += 1
                changed = True
            if not changed:
                break
        print(f"親子不整合の照合: {reopened_count}件の親Issueを再オープン")
        return reopened_count

    def pending_parent_cascade_is_current(self, issue_number: int, parent_number: int,
                                           parent_closed_at: str, pending_comment: dict[str, Any]) -> bool:
        match = PARENT_CASCADE_PENDING_MARKER.search(pending_comment.get("body", ""))
        if (not match or int(match.group(1)) != parent_number
                or parse_github_datetime(match.group(2)) != parse_github_datetime(parent_closed_at)):
            return False
        return match.group(3) == self.latest_parent_cascade_invalidation_event(issue_number)

    def post_parent_cascade_marker(self, child_number: int, parent_number: int,
                                   parent_closed_at: str, child_closed_at: str) -> None:
        marker = self.parent_cascade_marker(parent_number, parent_closed_at, child_closed_at)
        if any(
            comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and marker in comment.get("body", "")
            for comment in self.get_all_comments(child_number)
        ):
            return
        self.api.rest("POST", self.path(f"issues/{child_number}/comments"), {
            "body": f"{marker}\n親Issue #{parent_number} の正当なクローズに伴い、自動で閉じた記録。"
        })

    def parent_cascade_phase_marker(self, phase: str, parent_number: int,
                                    parent_closed_at: str) -> str:
        if phase not in {"started", "complete"}:
            raise ValueError(f"Unknown parent cascade phase: {phase}")
        return (
            f"<!-- board-lifecycle:parent-cascade:{phase}:v1 "
            f"parent={parent_number} parent_closed_at={self.timestamp_text(parent_closed_at)} -->"
        )

    def has_parent_cascade_phase_marker(self, phase: str, parent_number: int,
                                        parent_closed_at: str) -> bool:
        marker = self.parent_cascade_phase_marker(phase, parent_number, parent_closed_at)
        return any(
            comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and marker in comment.get("body", "")
            for comment in self.get_all_comments(parent_number)
        )

    def post_parent_cascade_phase_marker(self, phase: str, parent_number: int,
                                        parent_closed_at: str) -> None:
        marker = self.parent_cascade_phase_marker(phase, parent_number, parent_closed_at)
        if self.has_parent_cascade_phase_marker(phase, parent_number, parent_closed_at):
            return
        description = "開始" if phase == "started" else "完了"
        self.api.rest("POST", self.path(f"issues/{parent_number}/comments"), {
            "body": f"{marker}\nこのクローズ時点の親子一括クローズ処理の{description}記録。"
        })

    def has_completed_parent_cascade(self, issue: dict[str, Any]) -> bool:
        """Return true only for a completed cascade tied to this exact parent close."""
        parent_number = int(issue["number"])
        parent_closed_at = issue.get("closed_at")
        if issue.get("state") != "closed" or not parent_closed_at:
            return False
        if parse_github_datetime(parent_closed_at) < self.close_guard_merged_at():
            return False
        if self.read_field(parent_number, DECISION_FIELD) != "Done":
            return False
        if self.open_linked_pull_requests(parent_number):
            return False
        return self.has_parent_cascade_phase_marker("complete", parent_number, parent_closed_at)

    def has_valid_parent_cascade_close(self, issue: dict[str, Any]) -> bool:
        """Accept a Todo child only while the exact parent-driven close remains valid."""
        child_number = int(issue["number"])
        child_closed_at = issue.get("closed_at")
        if issue.get("state") != "closed" or not child_closed_at:
            return False
        child_closed_time = parse_github_datetime(child_closed_at)
        cutoff = self.close_guard_merged_at()
        if child_closed_time < cutoff:
            return False

        comments = self.get_all_comments(child_number)
        final_markers = [
            (int(match.group(1)), match.group(2), match.group(3), None)
            for comment in comments
            if comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and (match := PARENT_CASCADE_MARKER.search(comment.get("body", "")))
        ]
        pending_markers = [
            (int(match.group(1)), match.group(2), None, comment)
            for comment in comments
            if comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
            and (match := PARENT_CASCADE_PENDING_MARKER.search(comment.get("body", "")))
        ]
        markers = final_markers + pending_markers
        if not markers:
            return False

        for parent_number, marked_parent_closed_at, marked_child_closed_at, pending_comment in markers:
            if not self.is_descendant_of(child_number, parent_number):
                continue
            if marked_child_closed_at and parse_github_datetime(marked_child_closed_at) != child_closed_time:
                # A later independent close after reopening invalidates the old marker.
                continue
            parent = self.get_issue(parent_number)
            parent_closed_at = parent.get("closed_at")
            if parent.get("state") != "closed" or not parent_closed_at:
                continue
            if parse_github_datetime(marked_parent_closed_at) != parse_github_datetime(parent_closed_at):
                # The parent was reopened and closed again after this cascade record.
                continue
            if parse_github_datetime(parent_closed_at) < cutoff:
                continue
            if self.read_field(parent_number, DECISION_FIELD) != "Done":
                continue
            if self.open_linked_pull_requests(parent_number):
                continue
            if not self.has_parent_cascade_phase_marker("started", parent_number, parent_closed_at):
                continue
            if pending_comment is not None:
                if self.has_completed_parent_cascade(parent):
                    continue
                if not self.pending_parent_cascade_is_current(
                        child_number, parent_number, parent_closed_at, pending_comment):
                    continue
            return True
        return False

    def closed_issue_blockers(self, issue: dict[str, Any], decision: str | None,
                              open_pull_requests: list[int]) -> list[str]:
        if self.is_pre_cutover_closed_issue(issue):
            return []
        blockers = close_blockers(decision, open_pull_requests)
        if blockers and not open_pull_requests and self.has_valid_parent_cascade_close(issue):
            return []
        return blockers

    def parent_cascade_preflight_blockers(self, issue: dict[str, Any]) -> list[str]:
        number = int(issue["number"])
        decision = self.read_field(number, DECISION_FIELD)
        open_prs = self.open_linked_pull_requests(number)
        if issue.get("state") == "closed":
            # A child already closed on/after cutover must independently meet
            # the new rule, unless a still-valid parent cascade already covers it.
            return self.closed_issue_blockers(issue, decision, open_prs)
        return cascade_close_blockers(decision, open_prs)

    @staticmethod
    def is_current_issue_event(action: str, event_issue: dict[str, Any] | None,
                               current_issue: dict[str, Any]) -> bool:
        """Use current REST state first, then match the event to that transition."""
        expected_state = {"closed": "closed", "reopened": "open"}.get(action)
        if expected_state is None or current_issue.get("state") != expected_state:
            return False
        if not event_issue:
            return True
        if event_issue.get("state") and event_issue["state"] != expected_state:
            return False
        if action == "closed":
            event_closed_at = event_issue.get("closed_at")
            current_closed_at = current_issue.get("closed_at")
            if event_closed_at and current_closed_at:
                return parse_github_datetime(event_closed_at) == parse_github_datetime(current_closed_at)
            event_updated_at = event_issue.get("updated_at")
            current_updated_at = current_issue.get("updated_at")
            if event_updated_at and current_updated_at:
                return parse_github_datetime(event_updated_at) == parse_github_datetime(current_updated_at)
        return True

    def reject_close(self, number: int, blockers: list[str], subject: int | None = None) -> None:
        issue = self.get_issue(number)
        if issue.get("state") != "open":
            self.apply_reopen_reset(number, issue.get("closed_at"))
        else:
            # The root can already be open when a descendant blocks a parent cascade.
            self.set_field(issue, DECISION_FIELD, "Todo")
            self.set_field(issue, STATUS_FIELD, "Todo")
        blocker_key = hashlib.sha256("\n".join(blockers).encode("utf-8")).hexdigest()[:12]
        detail = "; ".join(blockers)
        if subject is not None:
            detail = f"Issue #{subject}: {detail}"
        self.post_guard_comment(
            number, blocker_key,
            f"自動チェックで閉じる条件を満たさないため、Issue #{number} を開き直し、Statusと判断状態をTodoへ戻した。理由: {detail}。"
        )

    def handle_closed(self, number: int, event_issue: dict[str, Any] | None = None,
                      trigger: str | None = None) -> None:
        trigger = trigger or f"Issue #{number} のクローズイベント"
        issue = self.get_issue(number)
        if not self.is_current_issue_event("closed", event_issue, issue):
            print(f"Issue #{number} is no longer closed; stale close event skipped")
            return
        if self.is_pre_cutover_closed_issue(issue):
            print(f"Issue #{number} was closed before the new rule's merge; grandfathered without changes")
            return
        decision = self.read_field(number, DECISION_FIELD)
        open_prs = self.open_linked_pull_requests(number)
        blockers = self.closed_issue_blockers(issue, decision, open_prs)
        if blockers:
            if self.open_descendants(number):
                reason = "親自身のクローズ条件が未達（" + "; ".join(blockers) + "）で、開いている子Issueも残っている"
                self.reconcile_parent_child_integrity(
                    [number], trigger, {number: reason}
                )
            else:
                self.reject_close(number, blockers)
            print(f"Rejected invalid close for Issue #{number}: {'; '.join(blockers)}")
            return

        if self.has_completed_parent_cascade(issue):
            # A completed cascade is not replayed: a child may have been
            # reopened later. In that case parent/child reconciliation reopens
            # the parent rather than closing the child again.
            self.sync_completion(number)
            self.reconcile_parent_child_integrity([number], trigger)
            print(f"Issue #{number}: 親子一括クローズは完了済み。子を再クローズしない")
            return

        descendants = self.descendants(number)
        # Preflight the complete tree before mutating any child, so a blocked
        # descendant cannot leave a half-closed hierarchy.
        blocked_descendants: list[tuple[int, list[str]]] = []
        for child_number in descendants:
            child = self.get_issue(child_number)
            if self.is_pre_cutover_closed_issue(child):
                print(f"Child Issue #{child_number} predates the new close rule; preserved during parent close")
                continue
            child_blockers = self.parent_cascade_preflight_blockers(child)
            if child_blockers:
                blocked_descendants.append((child_number, child_blockers))
        if blocked_descendants:
            for blocked_number, reasons in blocked_descendants:
                child = self.get_issue(blocked_number)
                if child.get("state") != "open":
                    self.apply_reopen_reset(blocked_number)
            reason_by_parent = {
                number: "子孫のクローズ条件を確認した後も、開いた子Issueが残った"
            }
            self.reconcile_parent_child_integrity(
                [number, *descendants], trigger, reason_by_parent
            )
            print(f"Rejected parent close for Issue #{number}; descendant blockers found")
            return

        # Close descendants deepest-first and set their Project status directly.
        # GITHUB_TOKEN does not start another workflow run, preventing a cascade loop.
        parent_closed_at = issue.get("closed_at")
        if not parent_closed_at:
            raise GitHubAPIError(f"親Issue #{number} のclosed_atがない")
        self.post_parent_cascade_phase_marker("started", number, parent_closed_at)
        for child_number in reversed(descendants):
            child = self.get_issue(child_number)
            if self.is_pre_cutover_closed_issue(child):
                print(f"Child Issue #{child_number} predates the new close rule; left unchanged")
                continue
            if child.get("state") != "closed":
                self.post_parent_cascade_pending_marker(child_number, number, parent_closed_at)
                self.set_issue_state(child_number, "closed")
                child = self.get_issue(child_number)
                child_closed_at = child.get("closed_at")
                if not child_closed_at:
                    raise GitHubAPIError(f"子Issue #{child_number} のclosed_atがない")
                self.post_parent_cascade_marker(child_number, number, parent_closed_at, child_closed_at)
            elif any(
                comment.get("user", {}).get("login") == GITHUB_ACTIONS_BOT_LOGIN
                and PARENT_CASCADE_PENDING_MARKER.search(comment.get("body", ""))
                and self.pending_parent_cascade_is_current(
                    child_number, number, parent_closed_at, comment
                )
                for comment in self.get_all_comments(child_number)
            ):
                child_closed_at = child.get("closed_at")
                if not child_closed_at:
                    raise GitHubAPIError(f"子Issue #{child_number} のclosed_atがない")
                self.post_parent_cascade_marker(child_number, number, parent_closed_at, child_closed_at)
            self.set_field(child, STATUS_FIELD, "Done")
        self.post_parent_cascade_phase_marker("complete", number, parent_closed_at)
        self.set_field(issue, STATUS_FIELD, "Done")
        print(f"Issue #{number} and {len(descendants)} child issues synchronized to Done")
        self.reconcile_parent_child_integrity([number, *descendants], trigger)
        for parent in self.parent_issues(number):
            if parent.repository.casefold() == self.repo.casefold():
                self.sync_completion(parent.number)

    def sync_completion(self, number: int) -> bool:
        issue = self.get_issue(number)
        decision = self.read_field(number, DECISION_FIELD)
        open_prs = self.open_linked_pull_requests(number)
        if issue.get("state") == "closed":
            if self.is_pre_cutover_closed_issue(issue):
                print(f"Issue #{number} was closed before the new rule's merge; grandfathered without changes")
                return False
            blockers = self.closed_issue_blockers(issue, decision, open_prs)
            if blockers:
                self.reject_close(number, blockers)
                return False
            if decision != "Done" and self.has_valid_parent_cascade_close(issue):
                self.set_field(issue, STATUS_FIELD, "Done")
                print(f"Issue #{number}: 正当な親Issueのクローズに伴う子としてStatus Doneを維持")
                return True
        local_children = sorted(
            child.number for child in self.child_issues(number)
            if child.repository.casefold() == self.repo.casefold()
        )
        child_statuses = [self.read_field(child, STATUS_FIELD) for child in local_children]
        if not completion_conditions(decision, child_statuses, open_prs):
            print(f"Issue #{number} is not ready for automatic Status Done")
            return False
        self.set_field(issue, STATUS_FIELD, "Done")
        print(f"Issue #{number}: 子Issue Done・未マージPRなし・Decision Done を確認")
        return True

    def handle_project_item(self, item_id: str, trigger: str = "Project照合") -> None:
        _, content = self.item_values(item_id)
        if (content.get("__typename") == "PullRequest"
                or content.get("repository", {}).get("nameWithOwner") != self.repo or not content.get("number")):
            print("Project item is not an Issue in the configured repository; skipped")
            return
        number = int(content["number"])
        issue = self.get_issue(number)
        if issue.get("state") == "closed":
            if self.is_pre_cutover_closed_issue(issue):
                print(f"Issue #{number} was closed before the new rule's merge; grandfathered without changes")
                return
            # Reuse the close handler so a scheduled poll can finish a parent
            # cascade if its original close event failed or was superseded.
            self.handle_closed(number, trigger=trigger)
        else:
            self.sync_completion(number)
        # The scheduled scan refreshes every item before processing any of them,
        # so parent checks see the same scan's child-field values.

    def poll_project(self, trigger: str = "Project照合") -> None:
        """Recheck Project field conditions that have no personal-Project event trigger."""
        items = self.project_issue_items()
        for item in items:
            self.refresh_item_values(item["id"])
        for item in items:
            self.handle_project_item(item["id"], trigger)
        self.reconcile_parent_child_integrity(
            [item["number"] for item in items], trigger,
            validate_closed_parents_before_reopen=True,
        )
        print(f"Project照合: {len(items)}件のIssueを確認")

    def reconcile_parent_child_project(self, trigger: str) -> None:
        """Run close validation/cascades, then repair remaining parent-child mismatches."""
        items = self.project_issue_items()
        for item in items:
            self.refresh_item_values(item["id"])
        for item in items:
            issue = self.get_issue(item["number"])
            if issue.get("state") == "closed" and not self.is_pre_cutover_closed_issue(issue):
                self.handle_closed(item["number"], trigger=trigger)
        self.reconcile_parent_child_integrity(
            [item["number"] for item in items], trigger,
            validate_closed_parents_before_reopen=True,
        )
        print(f"親子関係照合: Project内{len(items)}件のIssueを確認")

    def handle_merged_pr(self, pr_number: int) -> None:
        linked = self.api.graphql(self.PR_LINKS_QUERY,
                                  {"owner": self.owner, "name": self.name, "number": pr_number})
        pr = (linked.get("repository") or {}).get("pullRequest")
        if not pr:
            print(f"Pull request #{pr_number} not found; skipped")
            return
        issue_numbers = {
            int(issue["number"])
            for issue in pr.get("closingIssuesReferences", {}).get("nodes", [])
            if issue.get("repository", {}).get("nameWithOwner") == self.repo
        }
        # Refresh issues mentioned in the PR body too; their active relationship is
        # checked independently from each Issue timeline before changing Status.
        pr_details = self.api.rest("GET", self.path(f"pulls/{pr_number}"))
        issue_numbers.update(parse_issue_references(pr_details.get("body", ""), self.repo))
        for number in sorted(issue_numbers):
            self.sync_completion(number)

    def handle_opened(self, issue: dict[str, Any]) -> None:
        number = int(issue["number"])
        current = self.get_issue(number)
        explicit = is_explicit_no_po_review(current.get("body", ""),
                                            current.get("user", {}).get("login", ""), self.po_login)
        self.set_field(current, STATUS_FIELD, "Todo")
        self.set_field(current, DECISION_FIELD, "Done" if explicit else "Todo")
        print(f"Issue #{number} opened: Status Todo; Decision {'Done (PO明示)' if explicit else 'Todo'}")

    def inventory_tracking_issues(self) -> list[dict[str, Any]]:
        """Return every issue carrying the inventory tracker label, open or closed."""
        matching: list[dict[str, Any]] = []
        page = 1
        while True:
            query = urllib.parse.urlencode({
                "state": "all", "labels": INVENTORY_LABEL,
                "sort": "created", "direction": "desc", "per_page": 100, "page": page,
            })
            issues = self.api.rest("GET", self.path(f"issues?{query}"))
            matching.extend(issue for issue in issues if is_inventory_tracker(issue))
            if len(issues) < 100:
                return matching
            page += 1

    def count_new_issues_since(self, baseline: datetime, triggering_issue: dict[str, Any]) -> int:
        """Count newly created repository Issues, including the opening event itself."""
        count = 0
        seen_numbers: set[int] = set()

        def include(issue: dict[str, Any]) -> bool:
            nonlocal count
            number = int(issue["number"])
            if number in seen_numbers:
                return False
            seen_numbers.add(number)
            if not is_countable_inventory_issue(issue, baseline):
                return False
            count += 1
            return count >= INVENTORY_ISSUE_THRESHOLD

        trigger_number = int(triggering_issue["number"])
        trigger = self.get_issue(trigger_number)
        include(trigger)
        if count >= INVENTORY_ISSUE_THRESHOLD:
            return count

        page = 1
        stop = False
        while not stop:
            query = urllib.parse.urlencode({
                "state": "all", "sort": "created", "direction": "desc",
                "per_page": 100, "page": page,
            })
            issues = self.api.rest("GET", self.path(f"issues?{query}"))
            for issue in issues:
                created_at = parse_github_datetime(issue["created_at"])
                # Results are ordered newest first, so no later page can be in range.
                if created_at <= baseline:
                    stop = True
                    break
                if include(issue):
                    stop = True
                    break
            if len(issues) < 100:
                break
            page += 1
        return count

    def ensure_inventory_label(self) -> None:
        label_path = self.path(f"labels/{urllib.parse.quote(INVENTORY_LABEL, safe='')}")
        try:
            self.api.rest("GET", label_path)
            return
        except NotFound:
            pass
        try:
            self.api.rest("POST", self.path("labels"), {
                "name": INVENTORY_LABEL,
                "color": "1f6feb",
                "description": "未点検の追加分を棚卸しする追跡Issue",
            })
        except GitHubAPIError:
            # Another run or maintainer may have created the label concurrently.
            self.api.rest("GET", label_path)

    def create_inventory_tracking_issue(
        self, baseline: datetime, now: datetime, issue_count: int, reason: str,
    ) -> dict[str, Any]:
        self.ensure_inventory_label()
        body = f"""## 棚卸しの契機

{reason}。

- 基準点: {baseline.isoformat().replace('+00:00', 'Z')}
- 判定時刻: {now.isoformat().replace('+00:00', 'Z')}
- 基準点以降の新規Issue: {'10件以上' if issue_count >= INVENTORY_ISSUE_THRESHOLD else f'{issue_count}件'}

## 対象と完了条件

基準点以降に追加されたものを点検する。対象は新規Issue、既存Issueに紐づくルール・仕組み変更のPR、文書変更である。この棚卸し追跡Issue自身は対象から除く。

点検結果を完了確認HTMLにまとめ、POへ提示して判断を受ける。POの判断後にこのIssueを閉じることを棚卸し完了とする。

## Project

自動起票した追跡Issueは Project に追加し、Status と判断状態を Todo に設定する。スプリントと SP は未設定とし、点検に着手するときに手順に従って決める。
"""
        return self.api.rest("POST", self.path("issues"), {
            "title": "追加分の棚卸し",
            "body": body,
            "labels": [INVENTORY_LABEL],
        })

    def complete_inventory_tracker_initialization(self, tracker: dict[str, Any]) -> None:
        """Ensure an existing tracker is in the Project and fill only unset fields."""
        item_id = self.ensure_item(tracker)
        values, _ = self.refresh_item_values(item_id)
        for field_name in (STATUS_FIELD, DECISION_FIELD):
            if values.get(field_name) is None:
                self.set_field(tracker, field_name, "Todo")
            else:
                print(f"No-op: Issue #{tracker['number']} の{field_name}は既に設定済み。現在値を維持")

    def check_inventory_on_opened(
        self, triggering_issue: dict[str, Any], now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Evaluate and create at most one inventory tracker for an Issue-open event."""
        current = self.get_issue(int(triggering_issue["number"]))
        if is_inventory_tracker(current):
            print(f"Issue #{current['number']} is an inventory tracker; inventory trigger skipped")
            return None

        trackers = self.inventory_tracking_issues()
        open_trackers = [issue for issue in trackers if issue.get("state") == "open"]
        if open_trackers:
            numbers = ", ".join(f"#{issue['number']}" for issue in open_trackers)
            for tracker in open_trackers:
                current_tracker = self.get_issue(int(tracker["number"]))
                self.complete_inventory_tracker_initialization(current_tracker)
            print(f"Open inventory tracker already exists ({numbers}); initialization checked; no duplicate created")
            return None

        baseline = latest_completed_inventory_baseline(trackers)
        observed_at = now or datetime.now(timezone.utc)
        issue_count = self.count_new_issues_since(baseline, current)
        reason = inventory_trigger_reason(issue_count, baseline, observed_at)
        if reason is None:
            print(f"Inventory trigger not reached: {issue_count} new Issue(s) since {baseline.isoformat()}")
            return None

        tracker = self.create_inventory_tracking_issue(baseline, observed_at, issue_count, reason)
        self.ensure_item(tracker)
        self.set_field(tracker, STATUS_FIELD, "Todo")
        self.set_field(tracker, DECISION_FIELD, "Todo")
        print(f"Created inventory tracker Issue #{tracker['number']}: {reason}")
        return tracker

    def handle_opening_comment(self, issue: dict[str, Any], comment: dict[str, Any]) -> None:
        number = int(issue["number"])
        if comment.get("user", {}).get("login", "").casefold() != self.po_login.casefold():
            return
        if not is_explicit_no_po_review(comment.get("body", ""), self.po_login, self.po_login):
            return
        comments = self.get_comments(number)
        if not comments or str(comments[0].get("id")) != str(comment.get("id")):
            return
        try:
            created = self.get_issue(number).get("created_at", "")[:10]
            commented = comment.get("created_at", "")[:10]
            if created != commented:
                return
        except (TypeError, IndexError):
            return
        current = self.get_issue(number)
        self.set_field(current, DECISION_FIELD, "Done")
        print(f"Issue #{number}: POの起票時コメントを確認し、初期DecisionをDoneに設定")

    def handle_reopened(self, number: int, event_issue: dict[str, Any] | None = None) -> None:
        issue = self.get_issue(number)
        if not self.is_current_issue_event("reopened", event_issue, issue):
            print(f"Issue #{number} is no longer open; stale reopen event skipped")
            return
        self.post_parent_cascade_invalidation_marker(number, issue.get("updated_at"))
        self.set_field(issue, DECISION_FIELD, "Todo")
        self.set_field(issue, STATUS_FIELD, "Todo")
        print(f"Issue #{number} reopened: Status / Decision をTodoへリセット。Sprintは維持")

    def run(self, event_name: str, payload: dict[str, Any]) -> None:
        if event_name == "issues":
            action = payload.get("action")
            issue = payload.get("issue") or {}
            number = int(issue["number"])
            if action == "opened":
                self.handle_opened(issue)
            elif action == "reopened":
                self.handle_reopened(number, issue)
            elif action == "closed":
                self.handle_closed(number, issue, "Issueのクローズイベント")
            return
        if event_name == "issue_comment":
            issue = payload.get("issue") or {}
            if issue.get("pull_request"):
                return
            if payload.get("action") == "created":
                self.handle_opening_comment(issue, payload.get("comment") or {})
            return
        if event_name == "pull_request":
            pr = payload.get("pull_request") or {}
            if payload.get("action") == "closed" and pr.get("merged"):
                self.handle_merged_pr(int(pr["number"]))
            return
        if event_name in {"schedule", "workflow_dispatch"}:
            self.poll_project(event_name)


def append_step_summary(message: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not summary_path:
        return
    try:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(message.rstrip() + "\n")
    except OSError as error:
        print(f"GITHUB_STEP_SUMMARY に記録できない: {error}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Synchronize Issue lifecycle fields with the repository Project.")
    parser.add_argument("--inventory-check-only", action="store_true",
                        help="Run only the serialized new-Issue inventory trigger")
    parser.add_argument("--parent-child-reconciliation-only", action="store_true",
                        help="Validate closed Issues and reconcile parent-child state only")
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    repo_token = os.environ.get("GITHUB_TOKEN", "")
    project_token = os.environ.get("PROJECTS_PAT", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not repo or "/" not in repo:
        print("GITHUB_REPOSITORY is missing or invalid", file=sys.stderr)
        return 2
    if not repo_token:
        print("GITHUB_TOKEN が必要", file=sys.stderr)
        return 2
    if not event_path:
        print("GITHUB_EVENT_PATH is missing", file=sys.stderr)
        return 2
    try:
        with open(event_path, encoding="utf-8") as source:
            payload = json.load(source)
        event_name = os.environ.get("GITHUB_EVENT_NAME", "")
        pull_request = payload.get("pull_request") or {}
        head_repository = ((pull_request.get("head") or {}).get("repo") or {}).get("full_name")
        base_repository = ((pull_request.get("base") or {}).get("repo") or {}).get("full_name") or repo
        is_merged_fork_pr_close = (
            event_name == "pull_request" and payload.get("action") == "closed"
            and pull_request.get("merged")
            and (not head_repository or head_repository.casefold() != base_repository.casefold())
        )
        if not project_token:
            if is_merged_fork_pr_close:
                message = (f"PR #{pull_request.get('number', '?')} はマージ済みだが、PROJECTS_PAT が利用できないため "
                           "Issue・Project同期をスキップした。workflow_dispatch または次回の照合で再確認する。")
                print(message)
                append_step_summary(f"## 同期をスキップ\n\n{message}")
                return 0
            print("Projects read/write 権限を持つ PROJECTS_PAT が必要", file=sys.stderr)
            return 2
        api = GitHubAPI(repo_token, project_token)
        automation = BoardLifecycle(api, repo,
                                    os.environ.get("BOARD_PROJECT_ID", DEFAULT_PROJECT_ID),
                                    os.environ.get("BOARD_PO_LOGIN", DEFAULT_PO_LOGIN))
        if args.inventory_check_only and args.parent_child_reconciliation_only:
            print("inventory check and parent-child reconciliation modes cannot be combined", file=sys.stderr)
            return 2
        if args.inventory_check_only:
            if event_name != "issues" or payload.get("action") != "opened":
                print("--inventory-check-only requires an issues: opened event", file=sys.stderr)
                return 2
            automation.check_inventory_on_opened(payload.get("issue") or {})
        elif args.parent_child_reconciliation_only:
            automation.reconcile_parent_child_project(
                f"{event_name}イベント後の親子関係照合"
            )
        else:
            automation.run(event_name, payload)
    except (GitHubAPIError, ValueError) as error:
        print(f"Board lifecycle automation stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
