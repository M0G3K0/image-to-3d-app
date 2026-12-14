import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timedelta, timezone
from pathlib import Path

from board_lifecycle import (
    BoardLifecycle,
    GitHubAPIError,
    IssueReference,
    NotFound,
    PARENT_CASCADE_PENDING_MARKER,
    completion_conditions,
    close_blockers,
    is_explicit_no_po_review,
    is_countable_inventory_issue,
    inventory_trigger_reason,
    latest_completed_inventory_baseline,
    parse_github_datetime,
    parse_issue_references,
    parse_task_issue_references,
    parse_task_issue_numbers,
    main,
    should_update,
)


class PolicyTests(unittest.TestCase):
    def test_opening_exception_requires_po_and_explicit_phrase(self):
        self.assertTrue(is_explicit_no_po_review("PO確認不要", "M0G3K0", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("PO確認不要", "other-user", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("PO確認不要ではない", "M0G3K0", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("確認してください", "M0G3K0", "M0G3K0"))

    def test_close_guard_requires_done_and_still_blocks_open_linked_pr(self):
        self.assertIn("判断状態がDone以外（Todo）", close_blockers("Todo", []))
        self.assertIn("判断状態がDone以外（未設定）", close_blockers(None, []))
        self.assertEqual(close_blockers("Done", []), [])
        self.assertIn("判断状態がDone以外（In review）", close_blockers("In review", []))
        self.assertIn("未マージの紐づきPR: #12", close_blockers("Done", [12]))

    def test_cutover_comes_from_the_configured_pr_merged_at(self):
        class MergeTimeAPI:
            def __init__(self):
                self.paths = []

            def rest(self, method, path, body=None):
                self.paths.append((method, path))
                return {"merged": True, "merged_at": "2026-12-13T12:34:56Z"}

        api = MergeTimeAPI()
        lifecycle = BoardLifecycle(api, "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")
        with patch.dict("os.environ", {"BOARD_CLOSE_GUARD_PR_NUMBER": "314"}):
            first = lifecycle.close_guard_merged_at()
            second = lifecycle.close_guard_merged_at()

        self.assertEqual(first, parse_github_datetime("2026-12-13T12:34:56Z"))
        self.assertEqual(second, first)
        self.assertEqual(api.paths, [("GET", "/repos/M0G3K0/image-to-3d-app/pulls/314")])

    def test_parent_cascade_preflight_keeps_todo_children_but_not_open_prs_or_in_review(self):
        from board_lifecycle import cascade_close_blockers

        self.assertEqual(cascade_close_blockers("Todo", []), [])
        self.assertEqual(cascade_close_blockers(None, []), [])
        self.assertIn("子Issueの判断状態がIn review", cascade_close_blockers("In review", []))
        self.assertIn("子Issueの未マージ紐づきPR: #12", cascade_close_blockers("Todo", [12]))

    def test_completion_requires_all_three_conditions(self):
        self.assertTrue(completion_conditions("Done", [], []))
        self.assertTrue(completion_conditions("Done", ["Done", "Done"], []))
        self.assertFalse(completion_conditions("Todo", [], []))
        self.assertFalse(completion_conditions("Done", ["Todo"], []))
        self.assertFalse(completion_conditions("Done", [None], []))
        self.assertFalse(completion_conditions("Done", [], [12]))

    def test_task_lists_extract_child_issues_only(self):
        body = """\
Related #88 is not a task.
- [ ] #12 child issue
  - [x] https://github.com/M0G3K0/image-to-3d-app/issues/13
- [ ] [Pull request](https://github.com/M0G3K0/image-to-3d-app/pull/14)
"""
        self.assertEqual(parse_task_issue_numbers(body, "M0G3K0/image-to-3d-app"), {12, 13})
        self.assertEqual(parse_issue_references(
            "#12 https://github.com/M0G3K0/image-to-3d-app/issues/13 "
            "https://github.com/other/repo/issues/14", "M0G3K0/image-to-3d-app"), {12, 13})

    def test_task_list_parser_preserves_external_repository_identity(self):
        refs = parse_task_issue_references(
            "- [ ] https://github.com/other/repo/issues/12\n"
            "- [ ] M0G3K0/image-to-3d-app#13\n"
            "- [ ] #14",
            "M0G3K0/image-to-3d-app",
        )
        self.assertEqual(refs, {
            IssueReference("other/repo", 12),
            IssueReference("M0G3K0/image-to-3d-app", 13),
            IssueReference("M0G3K0/image-to-3d-app", 14),
        })
        self.assertEqual(parse_task_issue_numbers(
            "- [ ] https://github.com/other/repo/issues/12\n"
            "- [ ] #14", "M0G3K0/image-to-3d-app"), {14})

    def test_field_updates_are_idempotent(self):
        self.assertFalse(should_update("Todo", "Todo"))
        self.assertTrue(should_update("In Progress", "Todo"))
        self.assertTrue(should_update(None, "Todo"))


class RepositoryAndPaginationTests(unittest.TestCase):
    REPO = "M0G3K0/image-to-3d-app"

    def test_external_sub_issue_with_same_number_is_not_treated_as_local_child(self):
        class ChildAPI:
            def rest(self, method, path, body=None):
                if path.endswith("/issues/1"):
                    return {"number": 1, "body": "- [ ] https://github.com/other/repo/issues/12"}
                if "/issues/1/sub_issues?" in path:
                    return [{"number": 12, "repository_url": "https://api.github.com/repos/other/repo"}]
                raise AssertionError(f"Unexpected request: {method} {path}")

        lifecycle = BoardLifecycle(ChildAPI(), self.REPO, "project-node", "M0G3K0")

        self.assertEqual(lifecycle.child_issues(1), {IssueReference("other/repo", 12)})
        self.assertEqual(lifecycle.descendants(1), [])

    def test_external_parent_with_same_number_is_not_a_local_ancestor(self):
        class ParentAPI:
            def rest(self, method, path, body=None):
                if path.endswith("/issues/12/parent"):
                    return {"number": 1, "repository_url": "https://api.github.com/repos/other/repo"}
                if "/issues?" in path:
                    return []
                raise AssertionError(f"Unexpected request: {method} {path}")

        lifecycle = BoardLifecycle(ParentAPI(), self.REPO, "project-node", "M0G3K0")

        self.assertEqual(lifecycle.parent_issues(12), {IssueReference("other/repo", 1)})
        self.assertFalse(lifecycle.is_descendant_of(12, 1))

    def test_parent_task_reference_matches_repository_names_case_insensitively(self):
        class ParentAPI:
            def rest(self, method, path, body=None):
                if path.endswith("/issues/12/parent"):
                    raise NotFound(path)
                if "/issues?" in path:
                    return [{"number": 1, "body": "- [ ] https://github.com/m0g3k0/IMAGE-TO-3D-APP/issues/12"}]
                raise AssertionError(f"Unexpected request: {method} {path}")

        lifecycle = BoardLifecycle(ParentAPI(), self.REPO, "project-node", "M0G3K0")

        self.assertEqual(lifecycle.parent_issues(12), {IssueReference(self.REPO, 1)})
        self.assertTrue(lifecycle.is_descendant_of(12, 1))

    def test_linked_pull_request_timeline_reads_pages_after_the_first_100_events(self):
        class TimelineAPI:
            def __init__(self):
                self.paths = []

            def rest(self, method, path, body=None):
                self.paths.append(path)
                if "&page=1" in path:
                    return [{"event": "labeled"} for _ in range(100)]
                if "&page=2" in path:
                    return [
                        {"event": "cross-referenced", "source": {"issue": {
                            "number": 44, "pull_request": {"url": "https://api.github.com/repos/M0G3K0/image-to-3d-app/pulls/44"},
                            "repository": {"full_name": "M0G3K0/image-to-3d-app"},
                        }}},
                        {"event": "cross-referenced", "source": {"issue": {
                            "number": 45, "pull_request": {"url": "https://api.github.com/repos/other/repo/pulls/45"},
                            "repository": {"full_name": "other/repo"},
                        }}},
                    ]
                raise AssertionError(f"Unexpected request: {method} {path}")

        api = TimelineAPI()
        lifecycle = BoardLifecycle(api, self.REPO, "project-node", "M0G3K0")

        self.assertEqual(lifecycle.linked_pull_requests(5), [44])
        self.assertEqual(len(api.paths), 2)
        self.assertIn("page=1", api.paths[0])
        self.assertIn("page=2", api.paths[1])


class FakeLifecycle(BoardLifecycle):
    def __init__(self, states, fields, descendants=None, pr_links=None):
        self.repo = "M0G3K0/image-to-3d-app"
        self.owner, self.name = self.repo.split("/", 1)
        self.po_login = "M0G3K0"
        self.states = states
        self.fields = fields
        self.issues = {}
        self._descendants = descendants or {}
        self.pr_links = pr_links or {}
        self.comments = []
        self.parents = {}
        self.field_updates = []
        self.children = {}
        self.items = {}
        self.project_items = []
        self.comments_by_issue = {}
        self.state_updates = []
        self.next_comment_id = 1
        self.cutover_at = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

    def close_guard_merged_at(self):
        return self.cutover_at

    def get_issue(self, number):
        if number in self.issues:
            return self.issues[number]
        state = self.states.get(number, "open")
        issue = {"number": number, "state": state, "node_id": str(number),
                 "body": "", "created_at": "2026-12-12T10:00:00Z",
                 "closed_at": "2026-12-13T13:00:00Z" if state == "closed" else None,
                 "user": {"login": "M0G3K0"}}
        self.issues[number] = issue
        return issue

    def get_comments(self, number):
        return self.comments_by_issue.get(number, [])

    def get_all_comments(self, number):
        return self.comments_by_issue.get(number, [])

    def set_field(self, issue, field_name, option_name):
        number = issue["number"]
        self.field_updates.append((number, field_name, option_name))
        self.fields.setdefault(number, {})[field_name] = option_name
        return True

    def read_field(self, number, field_name):
        return self.fields.get(number, {}).get(field_name)

    def set_issue_state(self, number, state):
        self.state_updates.append((number, state))
        self.states[number] = state
        issue = self.get_issue(number)
        issue["state"] = state
        issue["closed_at"] = "2026-12-13T13:00:01Z" if state == "closed" else None

    def linked_pull_requests(self, number):
        return self.pr_links.get(number, [])

    def open_linked_pull_requests(self, number):
        return self.pr_links.get(number, [])

    def descendants(self, root_number):
        return self._descendants.get(root_number, [])

    def child_issues(self, number):
        return {
            child if isinstance(child, IssueReference) else IssueReference(self.repo, child)
            for child in self.children.get(number, [])
        }

    def item_values(self, item_id):
        return self.items[item_id]

    def refresh_item_values(self, item_id):
        return self.items[item_id]

    def project_issue_items(self):
        return self.project_items

    def parent_issues(self, child_number):
        return {
            parent if isinstance(parent, IssueReference) else IssueReference(self.repo, parent)
            for parent in self.parents.get(child_number, set())
        }

    def post_guard_comment(self, number, blocker_key, message):
        self.comments.append((number, blocker_key, message))

    def add_bot_comment(self, number, body):
        comment = {"id": self.next_comment_id, "body": body,
                   "created_at": "2026-12-13T13:00:02Z",
                   "user": {"login": "github-actions[bot]"}}
        self.next_comment_id += 1
        self.comments_by_issue.setdefault(number, []).append(comment)
        return comment

    def post_parent_cascade_marker(self, child_number, parent_number, parent_closed_at, child_closed_at):
        marker = self.parent_cascade_marker(parent_number, parent_closed_at, child_closed_at)
        self.add_bot_comment(child_number, f"{marker}\n親Issue #{parent_number} の自動クローズ記録。")

    def post_parent_cascade_pending_marker(self, child_number, parent_number, parent_closed_at):
        after = self.latest_parent_cascade_invalidation_event(child_number)
        marker = self.parent_cascade_pending_marker(parent_number, parent_closed_at, after)
        if any(marker in comment.get("body", "") for comment in self.get_all_comments(child_number)):
            return
        self.add_bot_comment(child_number, f"{marker}\n親Issue #{parent_number} の子クローズ予定記録。")

    def post_parent_cascade_invalidation_marker(self, number, event_at):
        event_time = event_at or "2026-12-13T13:00:03Z"
        marker = (f"<!-- board-lifecycle:parent-cascade-invalidated:v1 issue={number} "
                  f"event={self.timestamp_text(event_time)} -->")
        if any(marker in comment.get("body", "") for comment in self.get_all_comments(number)):
            return
        self.add_bot_comment(number, f"{marker}\n再オープンで旧親クローズ承認を無効化。")

    def post_parent_reopen_comment(self, parent_number, body):
        return self.add_bot_comment(parent_number, body)

    def update_parent_reopen_comment(self, comment_id, body):
        for comments in self.comments_by_issue.values():
            for comment in comments:
                if comment.get("id") == comment_id:
                    comment["body"] = body
                    return
        raise AssertionError(f"Unknown comment id: {comment_id}")

    def post_parent_cascade_phase_marker(self, phase, parent_number, parent_closed_at):
        marker = self.parent_cascade_phase_marker(phase, parent_number, parent_closed_at)
        if self.has_parent_cascade_phase_marker(phase, parent_number, parent_closed_at):
            return
        description = "開始" if phase == "started" else "完了"
        self.add_bot_comment(parent_number, f"{marker}\n親子一括クローズ処理の{description}記録。")


class TransitionTests(unittest.TestCase):
    def test_issue_opened_sets_status_todo_and_decision_from_po_marker(self):
        lifecycle = FakeLifecycle({1: "open", 2: "open"}, {1: {}, 2: {}})
        lifecycle.issues[1] = {"number": 1, "body": "PO確認不要", "node_id": "1", "user": {"login": "M0G3K0"}}
        lifecycle.issues[2] = {"number": 2, "body": "PO確認不要", "node_id": "2", "user": {"login": "someone"}}
        lifecycle.handle_opened(lifecycle.issues[1])
        lifecycle.handle_opened(lifecycle.issues[2])
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Done"})
        self.assertEqual(lifecycle.fields[2], {"Status": "Todo", "Decision": "Todo"})

    def test_only_first_same_day_po_comment_can_set_initial_decision(self):
        lifecycle = FakeLifecycle({1: "open"}, {1: {"Status": "Todo", "Decision": "Todo"}})
        comment = {"id": 101, "body": "PO確認不要", "created_at": "2026-12-12T10:30:00Z",
                   "user": {"login": "M0G3K0"}}
        lifecycle.issues[1] = {"number": 1, "state": "open", "node_id": "1",
                               "created_at": "2026-12-12T10:00:00Z", "user": {"login": "other"}}
        lifecycle.comments_by_issue[1] = [comment]
        lifecycle.handle_opening_comment(lifecycle.issues[1], comment)
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")

    def test_close_with_in_review_reopens_and_resets_both_fields(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "In review"}})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(len(lifecycle.comments), 1)

    def test_close_with_open_pr_reopens_issue(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "In Progress", "Decision": "Done"}},
                                  pr_links={1: [12]})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1]["Status"], "Todo")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Todo")

    def test_stale_close_event_is_ignored_when_issue_has_since_been_reopened(self):
        lifecycle = FakeLifecycle({1: "open"}, {1: {"Status": "In Progress", "Decision": "Done"}})
        old_close_event = {"state": "closed", "closed_at": "2026-12-13T12:59:00Z"}

        lifecycle.handle_closed(1, old_close_event)

        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "In Progress", "Decision": "Done"})
        self.assertEqual(lifecycle.field_updates, [])
        self.assertEqual(lifecycle.comments, [])

    def test_stale_close_event_is_ignored_after_a_newer_close_transition(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Done"}})
        current = lifecycle.get_issue(1)
        current["closed_at"] = "2026-12-13T13:00:01Z"
        old_close_event = {"state": "closed", "closed_at": "2026-12-13T13:00:00Z"}

        lifecycle.handle_closed(1, old_close_event)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Done"})
        self.assertEqual(lifecycle.field_updates, [])

    def test_stale_reopen_event_is_ignored_when_issue_is_now_closed(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Done"}})
        old_reopen_event = {"state": "open", "updated_at": "2026-12-13T12:59:00Z"}

        lifecycle.handle_reopened(1, old_reopen_event)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Done"})
        self.assertEqual(lifecycle.field_updates, [])

    def test_no_po_review_initial_done_is_allowed_but_reopen_invalidates_it(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Done"}})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")

        lifecycle.states[1] = "open"
        lifecycle.get_issue(1)["state"] = "open"
        lifecycle.handle_reopened(1)
        lifecycle.states[1] = "closed"
        issue = lifecycle.get_issue(1)
        issue["state"] = "closed"
        issue["closed_at"] = "2026-12-13T13:00:03Z"
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Todo")

    def test_close_reason_does_not_change_done_requirement(self):
        for reason in ("completed", "not_planned"):
            with self.subTest(reason=reason):
                lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Todo"}})
                lifecycle.get_issue(1)["state_reason"] = reason
                lifecycle.handle_closed(1)
                self.assertEqual(lifecycle.states[1], "open")

    def test_closed_todo_issue_is_reopened_and_both_fields_reset(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Todo", "Decision": "Todo"}})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})

    def test_closed_unset_decision_is_reopened(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done"}})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})

    def test_closed_done_issue_with_open_pr_is_reopened(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Done"}},
                                  pr_links={1: [12]})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})

    def test_pre_cutover_closed_todo_issue_is_grandfathered_in_event_and_poll(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Todo"}})
        issue = lifecycle.get_issue(1)
        issue["closed_at"] = "2026-12-13T11:59:59Z"
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Todo"})

        lifecycle.items["item-1"] = (
            {"Status": "Done", "Decision": "Todo"},
            {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.project_items = [{"id": "item-1", "number": 1,
                                    "values": lifecycle.items["item-1"][0]}]
        lifecycle.handle_project_item("item-1")
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Todo"})

    def test_pre_cutover_closed_child_does_not_block_or_get_reopened_by_parent_close(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "closed"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "In review"}},
            descendants={1: [2]},
        )
        child = lifecycle.get_issue(2)
        child["closed_at"] = "2026-12-13T11:00:00Z"
        lifecycle.fields[2]["Status"] = "In Progress"
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2]["Status"], "In Progress")
        self.assertEqual(lifecycle.fields[2]["Decision"], "In review")

    def test_cutover_timestamp_itself_is_in_scope(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Done", "Decision": "Todo"}})
        lifecycle.get_issue(1)["closed_at"] = "2026-12-13T12:00:00Z"
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "open")

    def test_parent_close_closes_all_descendants_and_sets_status_done(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open", 3: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"},
             3: {"Status": "In Progress", "Decision": "Done"}},
            descendants={1: [2, 3]},
        )
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states, {1: "closed", 2: "closed", 3: "closed"})
        self.assertEqual([lifecycle.fields[n]["Status"] for n in (1, 2, 3)], ["Done", "Done", "Done"])
        self.assertEqual(lifecycle.fields[2]["Decision"], "Todo")
        self.assertEqual(lifecycle.comments, [])
        self.assertTrue(lifecycle.comments_by_issue[2])
        self.assertTrue(lifecycle.comments_by_issue[3])

    def test_project_poll_preserves_todo_child_closed_by_legitimate_parent(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}
        lifecycle.handle_closed(1)
        lifecycle.items["item-2"] = (
            {"Status": "Done", "Decision": "Todo"},
            {"number": 2, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.project_items = [{"id": "item-2", "number": 2,
                                    "values": lifecycle.items["item-2"][0]}]
        lifecycle.handle_project_item("item-2")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2], {"Status": "Done", "Decision": "Todo"})

    def test_project_poll_finishes_parent_cascade_when_close_event_was_missed(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}
        lifecycle.items["item-1"] = (
            {"Status": "Todo", "Decision": "Done"},
            {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
        )

        lifecycle.handle_project_item("item-1")

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")
        self.assertEqual(lifecycle.fields[2], {"Status": "Done", "Decision": "Todo"})
        self.assertTrue(lifecycle.comments_by_issue[2])

    def test_parent_cascade_retry_after_parent_status_failure_preserves_decision(self):
        class FailsParentStatusOnce(FakeLifecycle):
            fail_parent_status = True

            def set_field(self, issue, field_name, option_name):
                if issue["number"] == 1 and field_name == "Status" and option_name == "Done" and self.fail_parent_status:
                    self.fail_parent_status = False
                    raise GitHubAPIError("simulated parent Status write failure")
                return super().set_field(issue, field_name, option_name)

        lifecycle = FailsParentStatusOnce(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )

        with self.assertRaisesRegex(GitHubAPIError, "simulated parent Status write failure"):
            lifecycle.handle_closed(1)

        parent = lifecycle.get_issue(1)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertTrue(lifecycle.has_completed_parent_cascade(parent))

        lifecycle.handle_closed(1)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Done"})
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2], {"Status": "Done", "Decision": "Todo"})

    def test_partial_parent_cascade_retry_uses_started_marker(self):
        class FailsChildStatusOnce(FakeLifecycle):
            fail_child_status = True

            def set_field(self, issue, field_name, option_name):
                if issue["number"] == 2 and field_name == "Status" and option_name == "Done" and self.fail_child_status:
                    self.fail_child_status = False
                    raise GitHubAPIError("simulated child Status write failure")
                return super().set_field(issue, field_name, option_name)

        lifecycle = FailsChildStatusOnce(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}

        with self.assertRaisesRegex(GitHubAPIError, "simulated child Status write failure"):
            lifecycle.handle_closed(1)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2]["Status"], "Todo")
        self.assertTrue(lifecycle.has_parent_cascade_phase_marker(
            "started", 1, "2026-12-13T13:00:00Z"))
        self.assertFalse(lifecycle.has_completed_parent_cascade(lifecycle.get_issue(1)))

        lifecycle.handle_closed(1)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2], {"Status": "Done", "Decision": "Todo"})

    def test_parent_cascade_retry_recovers_when_child_marker_post_fails(self):
        class FailsChildMarkerOnce(FakeLifecycle):
            fail_child_marker = True

            def post_parent_cascade_marker(self, child_number, parent_number, parent_closed_at, child_closed_at):
                if self.fail_child_marker:
                    self.fail_child_marker = False
                    raise GitHubAPIError("simulated child marker post failure")
                return super().post_parent_cascade_marker(
                    child_number, parent_number, parent_closed_at, child_closed_at
                )

        lifecycle = FailsChildMarkerOnce(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}

        with self.assertRaisesRegex(GitHubAPIError, "simulated child marker post failure"):
            lifecycle.handle_closed(1)

        child = lifecycle.get_issue(2)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertTrue(any(
            PARENT_CASCADE_PENDING_MARKER.search(comment.get("body", ""))
            for comment in lifecycle.get_all_comments(2)
        ))
        self.assertTrue(lifecycle.has_valid_parent_cascade_close(child))

        lifecycle.handle_closed(1)

        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Done")
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")
        self.assertEqual(lifecycle.states[2], "closed")
        self.assertEqual(lifecycle.fields[2], {"Status": "Done", "Decision": "Todo"})
        self.assertTrue(lifecycle.has_valid_parent_cascade_close(lifecycle.get_issue(2)))

    def test_reopen_invalidates_pending_parent_cascade_child_marker(self):
        class FailsChildMarkerOnce(FakeLifecycle):
            fail_child_marker = True

            def post_parent_cascade_marker(self, child_number, parent_number, parent_closed_at, child_closed_at):
                if self.fail_child_marker:
                    self.fail_child_marker = False
                    raise GitHubAPIError("simulated child marker post failure")
                return super().post_parent_cascade_marker(
                    child_number, parent_number, parent_closed_at, child_closed_at
                )

        lifecycle = FailsChildMarkerOnce(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}
        with self.assertRaisesRegex(GitHubAPIError, "simulated child marker post failure"):
            lifecycle.handle_closed(1)

        lifecycle.states[2] = "open"
        child = lifecycle.get_issue(2)
        child["state"] = "open"
        child["closed_at"] = None
        child["updated_at"] = "2026-12-13T13:00:03Z"
        lifecycle.handle_reopened(2)
        lifecycle.states[2] = "closed"
        child["state"] = "closed"
        child["closed_at"] = "2026-12-13T13:00:04Z"

        self.assertFalse(lifecycle.has_valid_parent_cascade_close(child))
        self.assertTrue(lifecycle.closed_issue_blockers(child, "Todo", []))

    def test_project_poll_reopens_parent_after_child_reopened_after_completed_cascade(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.children[1] = [2]
        lifecycle.handle_closed(1)

        lifecycle.states[2] = "open"
        child = lifecycle.get_issue(2)
        child["state"] = "open"
        child["closed_at"] = None
        lifecycle.handle_reopened(2)
        comments_after_reopen = len(lifecycle.comments_by_issue[2])
        lifecycle.items["parent-item"] = (
            {"Status": "Done", "Decision": "Done"},
            {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.project_items = [{"id": "parent-item", "number": 1,
                                    "values": lifecycle.items["parent-item"][0]}]

        lifecycle.project_items = [{"id": "parent-item", "number": 1,
                                    "values": lifecycle.items["parent-item"][0]}]
        lifecycle.poll_project("workflow_dispatch")

        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.states[2], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(lifecycle.fields[2], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(len(lifecycle.comments_by_issue[2]), comments_after_reopen)
        parent_reopen_comments = [
            comment for comment in lifecycle.comments_by_issue[1]
            if "board-lifecycle:parent-reopen:v1" in comment.get("body", "")
        ]
        self.assertEqual(len(parent_reopen_comments), 1)
        self.assertIn("開いている子Issue: #2", parent_reopen_comments[0]["body"])
        self.assertIn("契機: workflow_dispatch", parent_reopen_comments[0]["body"])

    def test_parent_cascade_marker_does_not_exempt_independent_child_close_after_reopen(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}
        lifecycle.handle_closed(1)
        child = lifecycle.get_issue(2)
        child["closed_at"] = "2026-12-13T13:00:03Z"
        lifecycle.states[2] = "closed"
        blockers = lifecycle.closed_issue_blockers(child, "Todo", [])
        self.assertTrue(blockers)
        self.assertFalse(lifecycle.has_valid_parent_cascade_close(child))

    def test_human_cannot_forge_parent_cascade_marker(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "closed"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "Todo"}},
        )
        lifecycle.parents[2] = {1}
        child = lifecycle.get_issue(2)
        marker = lifecycle.parent_cascade_marker(
            1, "2026-12-13T13:00:00Z", child["closed_at"]
        )
        lifecycle.comments_by_issue[2] = [{
            "body": marker,
            "user": {"login": "someone-else"},
        }]

        self.assertFalse(lifecycle.has_valid_parent_cascade_close(child))
        self.assertTrue(lifecycle.closed_issue_blockers(child, "Todo", []))

    def test_project_poll_reopens_cascade_child_when_parent_is_reopened(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.parents[2] = {1}
        lifecycle.handle_closed(1)
        lifecycle.states[1] = "open"
        lifecycle.get_issue(1)["state"] = "open"
        lifecycle.items["item-2"] = (
            {"Status": "Done", "Decision": "Todo"},
            {"number": 2, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.project_items = [{"id": "item-2", "number": 2,
                                    "values": lifecycle.items["item-2"][0]}]
        lifecycle.handle_project_item("item-2")
        self.assertEqual(lifecycle.states[2], "open")
        self.assertEqual(lifecycle.fields[2], {"Status": "Todo", "Decision": "Todo"})

    def test_blocked_child_prevents_partial_parent_cascade(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "In Progress", "Decision": "Todo"}},
            descendants={1: [2]}, pr_links={2: [22]},
        )
        lifecycle.children[1] = [2]
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states, {1: "open", 2: "open"})
        self.assertEqual(lifecycle.fields[1]["Status"], "Todo")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Todo")
        self.assertEqual(lifecycle.fields[2]["Status"], "In Progress")
        parent_reopen_comments = [
            comment for comment in lifecycle.comments_by_issue[1]
            if "board-lifecycle:parent-reopen:v1" in comment.get("body", "")
        ]
        self.assertEqual(len(parent_reopen_comments), 1)
        self.assertIn("開いている子Issue: #2", parent_reopen_comments[0]["body"])

    def test_parent_close_does_not_absorb_already_closed_invalid_child(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "closed"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        lifecycle.children[1] = [2]

        lifecycle.handle_closed(1)

        self.assertEqual(lifecycle.states, {1: "open", 2: "open"})
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(lifecycle.fields[2], {"Status": "Todo", "Decision": "Todo"})

    def test_reconciliation_reopens_parent_when_child_is_added_after_completed_close(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2]},
        )
        # The parent completed its cascade while it had no child. The later
        # relationship is discovered on the next reconciliation scan.
        lifecycle.children[1] = []
        lifecycle._descendants[1] = []
        lifecycle.handle_closed(1)
        lifecycle.children[1] = [2]
        lifecycle._descendants[1] = [2]

        reopened = lifecycle.reconcile_parent_child_integrity([1], "Issue編集後の照合")

        self.assertEqual(reopened, 1)
        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        comments = [c for c in lifecycle.comments_by_issue[1]
                    if "board-lifecycle:parent-reopen:v1" in c.get("body", "")]
        self.assertEqual(len(comments), 1)
        self.assertIn("開いている子Issue: #2", comments[0]["body"])

    def test_project_reconciliation_validates_close_that_occurs_during_scan(self):
        class ParentClosesDuringScan(FakeLifecycle):
            parent_reads = 0

            def get_issue(self, number):
                if number == 1:
                    self.parent_reads += 1
                    # The first read sees an open parent. Close it during the
                    # same Project scan, before the parent/child mismatch pass.
                    if self.parent_reads == 2:
                        self.states[1] = "closed"
                        issue = self.issues.get(1)
                        if issue is not None:
                            issue["state"] = "closed"
                            issue["closed_at"] = "2026-12-13T14:00:00Z"
                return super().get_issue(number)

        for scan_method in ("poll_project", "reconcile_parent_child_project"):
            with self.subTest(scan_method=scan_method):
                lifecycle = ParentClosesDuringScan(
                    {1: "open", 2: "open"},
                    {1: {"Status": "In Progress", "Decision": "Done"},
                     2: {"Status": "Todo", "Decision": "Todo"}},
                    descendants={1: [2]},
                )
                lifecycle.children[1] = [2]
                lifecycle.items["parent-item"] = (
                    {"Status": "In Progress", "Decision": "Done"},
                    {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
                )
                lifecycle.items["child-item"] = (
                    {"Status": "Todo", "Decision": "Todo"},
                    {"number": 2, "repository": {"nameWithOwner": lifecycle.repo}},
                )
                lifecycle.project_items = [
                    {"id": "parent-item", "number": 1,
                     "values": lifecycle.items["parent-item"][0]},
                    {"id": "child-item", "number": 2,
                     "values": lifecycle.items["child-item"][0]},
                ]

                getattr(lifecycle, scan_method)("workflow_dispatch")

                self.assertEqual(lifecycle.states, {1: "closed", 2: "closed"})
                self.assertEqual(lifecycle.fields[1]["Status"], "Done")
                self.assertEqual(lifecycle.fields[2]["Status"], "Done")
                self.assertTrue(lifecycle.has_parent_cascade_phase_marker(
                    "started", 1, "2026-12-13T14:00:00Z"))
                self.assertTrue(lifecycle.has_parent_cascade_phase_marker(
                    "complete", 1, "2026-12-13T14:00:00Z"))
                self.assertFalse(any(
                    "board-lifecycle:parent-reopen:v1" in comment.get("body", "")
                    for comment in lifecycle.get_all_comments(1)
                ))

    def test_reconciliation_evaluates_nested_parents_from_children_upward(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "closed", 3: "open"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "Done"},
             3: {"Status": "Todo", "Decision": "Todo"}},
            descendants={1: [2, 3], 2: [3]},
        )
        lifecycle.children.update({1: [2], 2: [3]})

        lifecycle.reconcile_parent_child_integrity([1], "workflow_dispatch")

        self.assertEqual(lifecycle.states, {1: "open", 2: "open", 3: "open"})
        self.assertEqual([number for number, state in lifecycle.state_updates if state == "open"], [2, 1])
        for number in (1, 2):
            self.assertEqual(lifecycle.fields[number], {"Status": "Todo", "Decision": "Todo"})
            comments = [c for c in lifecycle.comments_by_issue[number]
                        if "board-lifecycle:parent-reopen:v1" in c.get("body", "")]
            self.assertEqual(len(comments), 1)

    def test_reconciliation_recovers_pending_parent_reopen_without_duplicate_comment(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Todo"}},
        )
        lifecycle.children[1] = [2]
        comment = lifecycle.post_parent_reopen_comment(
            1, lifecycle.parent_reopen_comment_body(
                1, "2026-12-13T13:00:00Z", "子が開いている", [2], "workflow_dispatch"
            )
        )
        lifecycle.states[1] = "open"
        lifecycle.get_issue(1)["state"] = "open"

        lifecycle.reconcile_parent_child_integrity([1], "schedule")

        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(len(lifecycle.comments_by_issue[1]), 1)
        self.assertIn("state=complete", lifecycle.comments_by_issue[1][0]["body"])

    def test_reconciliation_retries_parent_reopen_after_field_write_failure(self):
        class FailingOnceLifecycle(FakeLifecycle):
            def __init__(self):
                super().__init__(
                    {1: "closed", 2: "open"},
                    {1: {"Status": "Done", "Decision": "Done"},
                     2: {"Status": "Todo", "Decision": "Todo"}},
                )
                self.children[1] = [2]
                self.fail_once = True

            def set_field(self, issue, field_name, option_name):
                if issue["number"] == 1 and field_name == "Decision" and self.fail_once:
                    self.fail_once = False
                    raise GitHubAPIError("simulated decision field failure")
                return super().set_field(issue, field_name, option_name)

        lifecycle = FailingOnceLifecycle()

        with self.assertRaisesRegex(GitHubAPIError, "simulated decision field failure"):
            lifecycle.reconcile_parent_child_integrity([1], "workflow_dispatch")
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Done"})
        self.assertEqual(len(lifecycle.comments_by_issue[1]), 1)

        lifecycle.reconcile_parent_child_integrity([1], "workflow_dispatch")

        self.assertEqual(lifecycle.states[1], "open")
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(len(lifecycle.comments_by_issue[1]), 1)
        self.assertIn("state=complete", lifecycle.comments_by_issue[1][0]["body"])

    def test_reopen_resets_status_and_decision_but_keeps_sprint(self):
        lifecycle = FakeLifecycle({1: "open"}, {1: {"Status": "In Progress", "Decision": "Done", "sprint": "ITM-001"}})
        lifecycle.handle_reopened(1)
        self.assertEqual(lifecycle.fields[1], {"Status": "Todo", "Decision": "Todo", "sprint": "ITM-001"})
        self.assertEqual(lifecycle.field_updates, [(1, "Decision", "Todo"), (1, "Status", "Todo")])

    def test_project_completion_sync_requires_decision_and_every_child_done(self):
        lifecycle = FakeLifecycle(
            {1: "open", 2: "closed", 3: "open"},
            {1: {"Status": "In Progress", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "Todo"},
             3: {"Status": "Todo", "Decision": "Todo"}},
        )
        lifecycle.children[1] = [2]
        self.assertTrue(lifecycle.sync_completion(1))
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")

    def test_schedule_and_manual_dispatch_use_same_project_poll(self):
        for event_name in ("schedule", "workflow_dispatch"):
            with self.subTest(event_name=event_name):
                lifecycle = FakeLifecycle(
                    {1: "open", 2: "open"},
                    {1: {"Status": "In Progress", "Decision": "Done"},
                     2: {"Status": "Todo", "Decision": "Todo"}},
                )
                lifecycle.items["item-1"] = (
                    {"Status": "In Progress", "Decision": "Done"},
                    {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
                )
                lifecycle.items["item-2"] = (
                    {"Status": "Todo", "Decision": "Todo"},
                    {"number": 2, "repository": {"nameWithOwner": lifecycle.repo}},
                )
                lifecycle.project_items = [
                    {"id": "item-1", "number": 1, "values": lifecycle.items["item-1"][0]},
                    {"id": "item-2", "number": 2, "values": lifecycle.items["item-2"][0]},
                ]

                lifecycle.run(event_name, {})

                self.assertEqual(lifecycle.fields[1]["Status"], "Done")
                self.assertEqual(lifecycle.fields[2]["Status"], "Todo")

    def test_manual_dispatch_is_main_only_and_shares_poll_concurrency(self):
        workflow = (Path(__file__).resolve().parents[1] / "workflows" / "board-lifecycle.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'", workflow)
        self.assertIn("github.event.action == 'closed'", workflow)
        self.assertIn("'close-cascade-and-project-poll'", workflow)
        self.assertIn("cancel-in-progress: false", workflow)

    def test_parent_reconciliation_runs_after_issue_and_pr_events_on_shared_lock(self):
        workflow = (Path(__file__).resolve().parents[1] / "workflows" / "board-lifecycle.yml").read_text()
        self.assertIn("types: [opened, edited, closed, reopened]", workflow)
        self.assertIn("parent-child-reconciliation:", workflow)
        self.assertIn("github.event_name == 'issue_comment'", workflow)
        self.assertIn("github.event_name == 'pull_request'", workflow)
        self.assertIn("needs: [synchronize]", workflow)
        self.assertIn("board-parent-child-reconciliation-global", workflow)
        self.assertIn("--parent-child-reconciliation-only", workflow)

    def test_scheduled_poll_rechecks_parent_after_project_field_edit(self):
        lifecycle = FakeLifecycle(
            {1: "open", 2: "open"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Done", "Decision": "Todo"}},
        )
        lifecycle.children[1] = [2]
        lifecycle.parents[2] = {1}
        lifecycle.items["project-item-1"] = (
            {"Status": "Todo", "Decision": "Done"},
            {"number": 1, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.items["project-item-2"] = (
            {"Status": "Done", "Decision": "Todo"},
            {"number": 2, "repository": {"nameWithOwner": lifecycle.repo}},
        )
        lifecycle.project_items = [
            {"id": "project-item-1", "number": 1, "values": lifecycle.items["project-item-1"][0]},
            {"id": "project-item-2", "number": 2, "values": lifecycle.items["project-item-2"][0]},
        ]

        lifecycle.run("schedule", {})

        self.assertEqual(lifecycle.fields[1]["Status"], "Done")

    def test_project_poll_loads_all_pages_and_only_repository_issues(self):
        class ProjectAPI:
            def graphql(self, query, variables, project=False):
                if "fields(first: 100)" in query:
                    return {"node": {"fields": {"nodes": [
                        {"id": "status-field", "name": "Status", "options": [
                            {"name": "Todo", "id": "status-todo"},
                            {"name": "Done", "id": "status-done"}]},
                        {"id": "decision-field", "name": "Decision", "options": [
                            {"name": "Todo", "id": "decision-todo"},
                            {"name": "In review", "id": "decision-review"},
                            {"name": "Done", "id": "decision-done"}]},
                    ]}}}
                self_project = "M0G3K0/image-to-3d-app"
                if variables.get("after") is None:
                    nodes = [{
                        "id": "issue-item",
                        "content": {"__typename": "Issue", "id": "issue-node", "number": 1,
                                    "repository": {"nameWithOwner": self_project}},
                        "fieldValues": {"nodes": [
                            {"name": "Todo", "field": {"name": "Status"}},
                            {"name": "Done", "field": {"id": "decision-field", "name": "Decision"}},
                        ]},
                    }, {
                        "id": "pull-item",
                        "content": {"__typename": "PullRequest", "id": "pr-node", "number": 1,
                                    "repository": {"nameWithOwner": self_project}},
                        "fieldValues": {"nodes": []},
                    }]
                    page_info = {"hasNextPage": True, "endCursor": "next-page"}
                else:
                    nodes = [{
                        "id": "other-repo-item",
                        "content": {"__typename": "Issue", "id": "other-node", "number": 2,
                                    "repository": {"nameWithOwner": "another/repo"}},
                        "fieldValues": {"nodes": []},
                    }]
                    page_info = {"hasNextPage": False, "endCursor": None}
                return {"node": {"items": {"nodes": nodes, "pageInfo": page_info}}}

        lifecycle = BoardLifecycle(ProjectAPI(), "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")

        items = lifecycle.project_issue_items()

        self.assertEqual([item["id"] for item in items], ["issue-item"])
        self.assertEqual(items[0]["values"], {"Status": "Todo", "Decision": "Done"})
        self.assertEqual(lifecycle.read_field(1, "Decision"), "Done")

    def test_child_close_rechecks_parent_completion(self):
        lifecycle = FakeLifecycle(
            {1: "open", 2: "closed"},
            {1: {"Status": "Todo", "Decision": "Done"},
             2: {"Status": "Todo", "Decision": "Done"}},
        )
        lifecycle.children[1] = [2]
        lifecycle.parents[2] = {1}
        lifecycle.handle_closed(2)
        self.assertEqual(lifecycle.fields[2]["Status"], "Done")
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")

    def test_merged_pr_rechecks_linked_issue(self):
        class FakeAPI:
            def graphql(self, query, variables, project=False):
                return {"repository": {"pullRequest": {"closingIssuesReferences": {
                    "nodes": [{"number": 1, "repository": {"nameWithOwner": "M0G3K0/image-to-3d-app"}}]
                }}}}

            def rest(self, method, path, body=None):
                return {"body": "Fixes #1"}

        lifecycle = FakeLifecycle({1: "open"}, {1: {"Status": "In Progress", "Decision": "Done"}})
        lifecycle.api = FakeAPI()
        lifecycle.handle_merged_pr(44)
        self.assertEqual(lifecycle.fields[1]["Status"], "Done")

    def test_project_field_write_is_idempotent_and_only_mutates_when_needed(self):
        class ProjectAPI:
            def __init__(self, current):
                self.current_status = current
                self.current_decision = "In review"
                self.mutations = []

            def graphql(self, query, variables, project=False):
                if "fields(first: 100)" in query:
                    return {"node": {"fields": {"nodes": [
                        {"id": "status-field", "name": "Status", "options": [
                            {"name": "Todo", "id": "todo-option"}, {"name": "Done", "id": "done-option"}]},
                        {"id": "decision-field", "name": "Decision", "options": [
                            {"name": "Todo", "id": "decision-todo"},
                            {"name": "In review", "id": "review-option"},
                            {"name": "Done", "id": "decision-done"}]},
                    ]}}}
                if "items(first: 100" in query:
                    return {"node": {"items": {"nodes": [{"id": "item-1", "content": {
                        "__typename": "Issue", "id": "issue-node", "number": 1,
                        "repository": {"nameWithOwner": "M0G3K0/image-to-3d-app"}},
                        "fieldValues": {"nodes": [
                            {"name": self.current_status, "optionId": "current-status-option",
                             "field": {"id": "status-field", "name": "Status"}},
                            {"name": self.current_decision, "optionId": "current-decision-option",
                             "field": {"id": "decision-field", "name": "Decision"}},
                        ]}}],
                        "pageInfo": {"hasNextPage": False}}}}
                if "fieldValues(first: 100)" in query:
                    return {"node": {"id": "item-1", "project": {"id": "project-node"},
                        "content": {"id": "issue-node", "number": 1,
                                    "repository": {"nameWithOwner": "M0G3K0/image-to-3d-app"}},
                        "fieldValues": {"nodes": [
                            {"name": self.current_status, "optionId": "current-status-option",
                             "field": {"id": "status-field", "name": "Status"}},
                            {"name": self.current_decision, "optionId": "current-decision-option",
                             "field": {"id": "decision-field", "name": "Decision"}},
                        ]}}}
                if "updateProjectV2ItemFieldValue" in query:
                    self.mutations.append(variables)
                    return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "item-1"}}}
                raise AssertionError("Unexpected GraphQL query")

        api = ProjectAPI("Todo")
        lifecycle = BoardLifecycle(api, "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")
        issue = {"number": 1, "node_id": "issue-node"}
        lifecycle.project_issue_items()
        self.assertEqual(lifecycle.read_field(1, "Decision"), "In review")
        self.assertFalse(lifecycle.set_field(issue, "Status", "Todo"))
        self.assertEqual(api.mutations, [])
        api.current_status = "In Progress"
        self.assertTrue(lifecycle.set_field(issue, "Status", "Todo"))
        self.assertEqual(len(api.mutations), 1)
        self.assertEqual(api.mutations[0]["optionId"], "todo-option")
        self.assertTrue(lifecycle.set_field(issue, "Decision", "Todo"))
        self.assertEqual(api.mutations[1]["fieldId"], "decision-field")
        self.assertEqual(api.mutations[1]["optionId"], "decision-todo")

    def test_close_guard_resolves_project_decision_field_by_schema(self):
        class ProjectAPI:
            def __init__(self):
                self.issue_state = "closed"
                self.values = {"Status": "Done", "Decision": "In review"}
                self.mutations = []
                self.comments = []

            def graphql(self, query, variables, project=False):
                if "fields(first: 100)" in query:
                    return {"node": {"fields": {"nodes": [
                        {"id": "status-field", "name": "Status", "options": [
                            {"name": "Todo", "id": "status-todo"},
                            {"name": "Done", "id": "status-done"}]},
                        {"id": "decision-field", "name": "Decision", "options": [
                            {"name": "Todo", "id": "decision-todo"},
                            {"name": "In review", "id": "decision-review"},
                            {"name": "Done", "id": "decision-done"}]},
                    ]}}}
                item = {
                    "id": "item-1", "project": {"id": "project-node"},
                    "content": {"__typename": "Issue", "id": "issue-node", "number": 1,
                                "repository": {"nameWithOwner": "M0G3K0/image-to-3d-app"}},
                    "fieldValues": {"nodes": [
                        {"name": self.values["Status"], "optionId": "status-current",
                         "field": {"id": "status-field", "name": "Status"}},
                        {"name": self.values["Decision"], "optionId": "decision-current",
                         "field": {"id": "decision-field", "name": "Decision"}},
                    ]},
                }
                if "items(first: 100" in query:
                    return {"node": {"items": {"nodes": [item],
                        "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
                if "fieldValues(first: 100)" in query:
                    return {"node": item}
                if "updateProjectV2ItemFieldValue" in query:
                    self.mutations.append(variables)
                    field_name = {"status-field": "Status", "decision-field": "Decision"}[variables["fieldId"]]
                    option_name = {"status-todo": "Todo", "status-done": "Done",
                                   "decision-todo": "Todo", "decision-review": "In review",
                                   "decision-done": "Done"}[variables["optionId"]]
                    self.values[field_name] = option_name
                    return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "item-1"}}}
                raise AssertionError("Unexpected GraphQL query")

            def rest(self, method, path, body=None):
                if path.endswith("/issues/1") and method == "GET":
                    return {"number": 1, "node_id": "issue-node", "state": self.issue_state}
                if path.endswith("/issues/1") and method == "PATCH":
                    self.issue_state = body["state"]
                    return {}
                if "/issues/1/sub_issues?" in path:
                    return []
                if "/issues/1/timeline?" in path:
                    return []
                if "/issues/1/comments?" in path:
                    return self.comments
                if "/issues/1/comments" in path and method == "POST":
                    self.comments.append({"body": body["body"]})
                    return {}
                raise AssertionError(f"Unexpected REST request: {method} {path}")

        api = ProjectAPI()
        lifecycle = BoardLifecycle(api, "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")
        lifecycle._close_guard_merged_at = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        api.rest = lambda method, path, body=None: (
            {"number": 1, "node_id": "issue-node", "state": api.issue_state,
             "closed_at": "2026-12-13T13:00:00Z"}
            if path.endswith("/issues/1") and method == "GET"
            else ProjectAPI.rest(api, method, path, body)
        )

        lifecycle.handle_closed(1)

        self.assertEqual(api.issue_state, "open")
        self.assertEqual(api.values, {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual([mutation["fieldId"] for mutation in api.mutations],
                         ["decision-field", "status-field"])
        self.assertEqual(len(api.comments), 2)
        self.assertIn("parent-cascade-invalidated", api.comments[0]["body"])
        self.assertIn("close-guard", api.comments[1]["body"])

    def test_project_fields_rejects_ambiguous_decision_field(self):
        class ProjectAPI:
            def graphql(self, query, variables, project=False):
                return {"node": {"fields": {"nodes": [
                    {"id": "status-field", "name": "Status", "options": [
                        {"name": "Todo", "id": "status-todo"},
                        {"name": "Done", "id": "status-done"}]},
                    {"id": "review-field-a", "name": "Review A", "options": [
                        {"name": "Todo", "id": "a-todo"},
                        {"name": "In review", "id": "a-review"},
                        {"name": "Done", "id": "a-done"}]},
                    {"id": "review-field-b", "name": "Review B", "options": [
                        {"name": "Todo", "id": "b-todo"},
                        {"name": "In review", "id": "b-review"},
                        {"name": "Done", "id": "b-done"}]},
                ]}}}

        lifecycle = BoardLifecycle(ProjectAPI(), "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")
        with self.assertRaisesRegex(GitHubAPIError, "判断状態フィールドを一意に特定できない"):
            lifecycle.project_fields()

    def test_project_fields_excludes_status_by_id_from_decision_candidates(self):
        class ProjectAPI:
            def graphql(self, query, variables, project=False):
                return {"node": {"fields": {"nodes": [
                    {"id": "status-field", "name": "Status", "options": [
                        {"name": "Todo", "id": "status-todo"},
                        {"name": "In review", "id": "status-review"},
                        {"name": "Done", "id": "status-done"}]},
                    {"id": "decision-field", "name": "disicion", "options": [
                        {"name": "Todo", "id": "decision-todo"},
                        {"name": "In review", "id": "decision-review"},
                        {"name": "Done", "id": "decision-done"}]},
                ]}}}

        lifecycle = BoardLifecycle(ProjectAPI(), "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")

        definitions = lifecycle.project_fields()

        self.assertEqual(definitions["Status"].id, "status-field")
        self.assertEqual(definitions["Decision"].id, "decision-field")


class EntryPointTests(unittest.TestCase):
    def run_main_with_event(self, payload, event_name="pull_request"):
        with tempfile.TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            summary_path = Path(directory) / "summary.md"
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            environment = {
                "GITHUB_REPOSITORY": "M0G3K0/image-to-3d-app",
                "GITHUB_TOKEN": "repo-token",
                "GITHUB_EVENT_NAME": event_name,
                "GITHUB_EVENT_PATH": str(event_path),
                "GITHUB_STEP_SUMMARY": str(summary_path),
            }
            with patch.dict(os.environ, environment, clear=True), contextlib.redirect_stdout(io.StringIO()):
                result = main([])
            summary = summary_path.read_text(encoding="utf-8") if summary_path.exists() else ""
            return result, summary

    def test_merged_fork_pr_without_projects_secret_is_logged_and_succeeds(self):
        payload = {
            "action": "closed",
            "pull_request": {
                "number": 42,
                "merged": True,
                "head": {"repo": {"full_name": "contributor/fork"}},
                "base": {"repo": {"full_name": "M0G3K0/image-to-3d-app"}},
            },
        }

        result, summary = self.run_main_with_event(payload)

        self.assertEqual(result, 0)
        self.assertIn("PROJECTS_PAT が利用できないため", summary)
        self.assertIn("次回の照合で再確認", summary)

    def test_merged_same_repository_pr_without_projects_secret_remains_an_error(self):
        payload = {
            "action": "closed",
            "pull_request": {
                "number": 43,
                "merged": True,
                "head": {"repo": {"full_name": "M0G3K0/image-to-3d-app"}},
                "base": {"repo": {"full_name": "M0G3K0/image-to-3d-app"}},
            },
        }

        result, summary = self.run_main_with_event(payload)

        self.assertEqual(result, 2)
        self.assertEqual(summary, "")

    def test_no_pull_request_target_trigger_is_added(self):
        workflow = (Path(__file__).resolve().parents[1] / "workflows" / "board-lifecycle.yml").read_text()
        self.assertNotIn("pull_request_target:", workflow)

    def test_parent_child_reconciliation_entry_point_uses_project_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"action": "edited"}), encoding="utf-8")
            environment = {
                "GITHUB_REPOSITORY": "M0G3K0/image-to-3d-app",
                "GITHUB_TOKEN": "repo-token",
                "PROJECTS_PAT": "project-token",
                "GITHUB_EVENT_NAME": "issues",
                "GITHUB_EVENT_PATH": str(event_path),
            }
            automation = Mock()
            with patch.dict(os.environ, environment, clear=True), \
                    patch("board_lifecycle.BoardLifecycle", return_value=automation), \
                    contextlib.redirect_stdout(io.StringIO()):
                result = main(["--parent-child-reconciliation-only"])

        self.assertEqual(result, 0)
        automation.reconcile_parent_child_project.assert_called_once_with("issuesイベント後の親子関係照合")


class InventoryTriggerTests(unittest.TestCase):
    BASELINE = datetime(2026, 12, 6, 9, 18, 19, tzinfo=timezone.utc)

    def test_count_uses_strictly_later_created_at_and_excludes_trackers_and_prs(self):
        issue_at_baseline = {"number": 1, "created_at": "2026-12-06T09:18:19Z"}
        issue_after_baseline = {"number": 2, "created_at": "2026-12-06T09:18:20Z"}
        tracker = {"number": 3, "created_at": "2026-12-06T09:18:20Z",
                   "labels": [{"name": "inventory-check"}]}
        pull_request = {"number": 4, "created_at": "2026-12-06T09:18:20Z",
                        "pull_request": {"url": "https://api.github.com/repos/example/repo/pulls/4"}}

        self.assertFalse(is_countable_inventory_issue(issue_at_baseline, self.BASELINE))
        self.assertTrue(is_countable_inventory_issue(issue_after_baseline, self.BASELINE))
        self.assertFalse(is_countable_inventory_issue(tracker, self.BASELINE))
        self.assertFalse(is_countable_inventory_issue(pull_request, self.BASELINE))

    def test_ten_issue_threshold_and_seven_day_fallback(self):
        before_seven_days = self.BASELINE + timedelta(days=7) - timedelta(seconds=1)
        at_seven_days = self.BASELINE + timedelta(days=7)

        self.assertIsNotNone(inventory_trigger_reason(10, self.BASELINE, before_seven_days))
        self.assertIsNone(inventory_trigger_reason(9, self.BASELINE, before_seven_days))
        self.assertEqual(
            inventory_trigger_reason(1, self.BASELINE, at_seven_days),
            "基準点から7日以上が経過し、未点検の新規Issueが1件以上",
        )
        self.assertIsNone(inventory_trigger_reason(0, self.BASELINE, at_seven_days))

    def test_opening_event_issue_is_counted_even_before_issue_list_includes_it(self):
        trigger = {"number": 12, "created_at": "2026-12-13T09:18:19Z", "labels": []}

        class CountAPI:
            def rest(self, method, path, body=None):
                if path.endswith("/issues/12"):
                    return trigger
                if "/issues?" in path:
                    return [{"number": 11, "created_at": "2026-12-06T09:18:19Z", "labels": []}]
                raise AssertionError(f"Unexpected request: {method} {path}")

        lifecycle = BoardLifecycle(CountAPI(), "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")

        count = lifecycle.count_new_issues_since(self.BASELINE, trigger)

        self.assertEqual(count, 1)
        self.assertEqual(parse_github_datetime(trigger["created_at"]), self.BASELINE + timedelta(days=7))

    def test_seven_day_fallback_creates_tracker_with_the_triggering_issue_as_its_one_count(self):
        current = {"number": 30, "state": "open", "created_at": "2026-12-13T09:18:19Z", "labels": []}

        class FallbackLifecycle(BoardLifecycle):
            def __init__(self):
                self.repo = "M0G3K0/image-to-3d-app"
                self.created_reason = None

            def get_issue(self, number):
                return current

            def inventory_tracking_issues(self):
                return []

            def count_new_issues_since(self, baseline, triggering_issue):
                self.asserted_baseline = baseline
                self.asserted_trigger = triggering_issue["number"]
                return 1

            def create_inventory_tracking_issue(self, baseline, now, count, reason):
                self.created_reason = reason
                return {"number": 99, "state": "open", "labels": [{"name": "inventory-check"}]}

            def ensure_item(self, issue):
                return "project-item-99"

            def set_field(self, issue, name, value):
                return True

        lifecycle = FallbackLifecycle()

        created = lifecycle.check_inventory_on_opened(
            current, now=self.BASELINE + timedelta(days=7),
        )

        self.assertEqual(created["number"], 99)
        self.assertEqual(lifecycle.asserted_baseline, self.BASELINE)
        self.assertEqual(lifecycle.asserted_trigger, 30)
        self.assertEqual(lifecycle.created_reason,
                         "基準点から7日以上が経過し、未点検の新規Issueが1件以上")

    def test_not_planned_tracker_does_not_advance_baseline(self):
        issues = [
            {"number": 20, "state": "closed", "state_reason": "not_planned",
             "closed_at": "2026-12-13T09:00:00Z", "labels": [{"name": "inventory-check"}]},
        ]

        self.assertEqual(latest_completed_inventory_baseline(issues), self.BASELINE)

    def test_latest_completed_tracker_is_the_next_baseline(self):
        issues = [
            {"number": 20, "state": "closed", "state_reason": "completed",
             "closed_at": "2026-12-12T09:00:00Z", "labels": [{"name": "inventory-check"}]},
            {"number": 21, "state": "closed", "state_reason": "not_planned",
             "closed_at": "2026-12-13T09:00:00Z", "labels": [{"name": "inventory-check"}]},
        ]

        self.assertEqual(latest_completed_inventory_baseline(issues),
                         parse_github_datetime("2026-12-12T09:00:00Z"))

    def test_retry_repairs_tracker_after_project_registration_failure(self):
        current = {"number": 30, "state": "open", "created_at": "2026-12-13T10:00:00Z", "labels": []}

        class RetryingLifecycle(BoardLifecycle):
            def __init__(self):
                self.repo = "M0G3K0/image-to-3d-app"
                self.tracker = None
                self.create_count = 0
                self.add_attempts = 0
                self.fail_first_add = True
                self.project_values = {}
                self.field_sets = []

            def get_issue(self, number):
                if number == current["number"]:
                    return current
                return self.tracker

            def inventory_tracking_issues(self):
                return [self.tracker] if self.tracker else []

            def count_new_issues_since(self, baseline, triggering_issue):
                return 10

            def create_inventory_tracking_issue(self, baseline, now, count, reason):
                self.create_count += 1
                self.tracker = {"number": 99, "node_id": "tracker-node", "state": "open",
                                "labels": [{"name": "inventory-check"}]}
                return self.tracker

            def ensure_item(self, issue):
                self.add_attempts += 1
                if self.fail_first_add:
                    self.fail_first_add = False
                    raise GitHubAPIError("temporary Project add failure")
                return "project-item-99"

            def refresh_item_values(self, item_id):
                self.asserted_item_id = item_id
                return dict(self.project_values), {}

            def set_field(self, issue, name, value):
                self.field_sets.append((issue["number"], name, value))
                self.project_values[name] = value
                return True

        lifecycle = RetryingLifecycle()

        with self.assertRaisesRegex(GitHubAPIError, "temporary Project add failure"):
            lifecycle.check_inventory_on_opened(current)

        result = lifecycle.check_inventory_on_opened(current)

        self.assertIsNone(result)
        self.assertEqual(lifecycle.create_count, 1)
        self.assertEqual(lifecycle.add_attempts, 2)
        self.assertEqual(lifecycle.asserted_item_id, "project-item-99")
        self.assertEqual(lifecycle.project_values, {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual(lifecycle.field_sets, [(99, "Status", "Todo"), (99, "Decision", "Todo")])

    def test_retry_fills_only_unset_fields_on_tracker_already_in_use(self):
        current = {"number": 30, "state": "open", "created_at": "2026-12-13T10:00:00Z", "labels": []}
        tracker = {"number": 29, "node_id": "tracker-node", "state": "open",
                   "labels": [{"name": "inventory-check"}]}

        class ExistingTrackerLifecycle(BoardLifecycle):
            def __init__(self):
                self.repo = "M0G3K0/image-to-3d-app"
                self.project_values = {"Status": "In Progress", "Decision": None}
                self.field_sets = []
                self.project_registration_checks = []
                self.created = False

            def get_issue(self, number):
                return current if number == current["number"] else tracker

            def inventory_tracking_issues(self):
                return [tracker]

            def ensure_item(self, issue):
                self.project_registration_checks.append(issue["number"])
                return "project-item-29"

            def refresh_item_values(self, item_id):
                self.asserted_item_id = item_id
                return dict(self.project_values), {}

            def set_field(self, issue, name, value):
                self.field_sets.append((issue["number"], name, value))
                self.project_values[name] = value
                return True

            def create_inventory_tracking_issue(self, *args):
                self.created = True
                raise AssertionError("An existing open tracker must prevent duplicate creation")

        lifecycle = ExistingTrackerLifecycle()

        result = lifecycle.check_inventory_on_opened(current)

        self.assertIsNone(result)
        self.assertEqual(lifecycle.project_registration_checks, [29])
        self.assertEqual(lifecycle.asserted_item_id, "project-item-29")
        self.assertEqual(lifecycle.project_values, {"Status": "In Progress", "Decision": "Todo"})
        self.assertEqual(lifecycle.field_sets, [(29, "Decision", "Todo")])
        self.assertFalse(lifecycle.created)

    def test_new_tracker_is_explicitly_added_to_project_with_todo_fields(self):
        current = {"number": 30, "state": "open", "created_at": "2026-12-13T10:00:00Z", "labels": []}

        class CreatingLifecycle(BoardLifecycle):
            def __init__(self):
                self.repo = "M0G3K0/image-to-3d-app"
                self.created_issue = None
                self.project_adds = []
                self.field_sets = []

            def get_issue(self, number):
                return current

            def inventory_tracking_issues(self):
                return []

            def count_new_issues_since(self, baseline, triggering_issue):
                return 10

            def create_inventory_tracking_issue(self, baseline, now, count, reason):
                return {"number": 99, "state": "open", "labels": [{"name": "inventory-check"}]}

            def ensure_item(self, issue):
                self.project_adds.append(issue["number"])
                return "project-item-99"

            def set_field(self, issue, name, value):
                self.field_sets.append((issue["number"], name, value))
                return True

        lifecycle = CreatingLifecycle()

        created = lifecycle.check_inventory_on_opened(current)

        self.assertEqual(created["number"], 99)
        self.assertEqual(lifecycle.project_adds, [99])
        self.assertEqual(lifecycle.field_sets, [(99, "Status", "Todo"), (99, "Decision", "Todo")])

    def test_tracker_creation_uses_dedicated_label_and_describes_inventory_scope(self):
        class LabelAndIssueAPI:
            def __init__(self):
                self.calls = []

            def rest(self, method, path, body=None):
                self.calls.append((method, path, body))
                if method == "GET" and path.endswith("/labels/inventory-check"):
                    raise NotFound(path)
                if method == "POST" and path.endswith("/labels"):
                    return {"name": body["name"]}
                if method == "POST" and path.endswith("/issues"):
                    return {"number": 77, **body}
                raise AssertionError(f"Unexpected request: {method} {path}")

        api = LabelAndIssueAPI()
        lifecycle = BoardLifecycle(api, "M0G3K0/image-to-3d-app", "project-node", "M0G3K0")

        created = lifecycle.create_inventory_tracking_issue(
            self.BASELINE, self.BASELINE + timedelta(days=7), 1,
            "基準点から7日以上が経過し、未点検の新規Issueが1件以上",
        )

        self.assertEqual(created["number"], 77)
        self.assertEqual(api.calls[1][2]["name"], "inventory-check")
        issue_body = api.calls[-1][2]
        self.assertEqual(issue_body["labels"], ["inventory-check"])
        self.assertIn("既存Issueに紐づくルール・仕組み変更のPR", issue_body["body"])
        self.assertIn("文書変更", issue_body["body"])
        self.assertIn("POの判断後にこのIssueを閉じることを棚卸し完了とする", issue_body["body"])

    def test_inventory_job_only_handles_open_events_and_has_its_own_lock(self):
        workflow = (Path(__file__).resolve().parents[1] / "workflows" / "board-lifecycle.yml").read_text()
        self.assertIn("if: github.event_name == 'issues' && github.event.action == 'opened'", workflow)
        self.assertIn("group: board-inventory-check", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("--inventory-check-only", workflow)


if __name__ == "__main__":
    unittest.main()
