import unittest
from pathlib import Path

from board_lifecycle import (
    BoardLifecycle,
    GitHubAPIError,
    completion_conditions,
    close_blockers,
    is_explicit_no_po_review,
    parse_issue_references,
    parse_task_issue_numbers,
    should_update,
)


class PolicyTests(unittest.TestCase):
    def test_opening_exception_requires_po_and_explicit_phrase(self):
        self.assertTrue(is_explicit_no_po_review("PO確認不要", "M0G3K0", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("PO確認不要", "other-user", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("PO確認不要ではない", "M0G3K0", "M0G3K0"))
        self.assertFalse(is_explicit_no_po_review("確認してください", "M0G3K0", "M0G3K0"))

    def test_close_guard_rejects_only_in_review_or_an_open_linked_pr(self):
        self.assertEqual(close_blockers("Todo", []), [])
        self.assertEqual(close_blockers("Done", []), [])
        self.assertEqual(close_blockers("In review", []), ["判断状態がIn review"])
        self.assertIn("未マージの紐づきPR: #12", close_blockers("Todo", [12]))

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

    def test_field_updates_are_idempotent(self):
        self.assertFalse(should_update("Todo", "Todo"))
        self.assertTrue(should_update("In Progress", "Todo"))
        self.assertTrue(should_update(None, "Todo"))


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

    def get_issue(self, number):
        if number in self.issues:
            return self.issues[number]
        state = self.states.get(number, "open")
        return {"number": number, "state": state, "node_id": str(number),
                "body": "", "created_at": "2026-12-12T10:00:00Z",
                "user": {"login": "M0G3K0"}}

    def get_comments(self, number):
        return self.comments_by_issue.get(number, [])

    def set_field(self, issue, field_name, option_name):
        number = issue["number"]
        self.field_updates.append((number, field_name, option_name))
        self.fields.setdefault(number, {})[field_name] = option_name
        return True

    def read_field(self, number, field_name):
        return self.fields.get(number, {}).get(field_name)

    def set_issue_state(self, number, state):
        self.states[number] = state

    def linked_pull_requests(self, number):
        return self.pr_links.get(number, [])

    def open_linked_pull_requests(self, number):
        return self.pr_links.get(number, [])

    def descendants(self, root_number):
        return self._descendants.get(root_number, [])

    def child_issues(self, number):
        return set(self.children.get(number, []))

    def item_values(self, item_id):
        return self.items[item_id]

    def refresh_item_values(self, item_id):
        return self.items[item_id]

    def project_issue_items(self):
        return self.project_items

    def parent_issues(self, child_number):
        return self.parents.get(child_number, set())

    def post_guard_comment(self, number, blocker_key, message):
        self.comments.append((number, blocker_key, message))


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

    def test_closed_todo_issue_is_allowed_and_status_becomes_done(self):
        lifecycle = FakeLifecycle({1: "closed"}, {1: {"Status": "Todo", "Decision": "Todo"}})
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states[1], "closed")
        self.assertEqual(lifecycle.fields[1], {"Status": "Done", "Decision": "Todo"})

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

    def test_blocked_child_prevents_partial_parent_cascade(self):
        lifecycle = FakeLifecycle(
            {1: "closed", 2: "open"},
            {1: {"Status": "Done", "Decision": "Done"},
             2: {"Status": "In Progress", "Decision": "Todo"}},
            descendants={1: [2]}, pr_links={2: [22]},
        )
        lifecycle.handle_closed(1)
        self.assertEqual(lifecycle.states, {1: "open", 2: "open"})
        self.assertEqual(lifecycle.fields[1]["Status"], "Todo")
        self.assertEqual(lifecycle.fields[1]["Decision"], "Todo")
        self.assertEqual(lifecycle.fields[2]["Status"], "In Progress")
        self.assertTrue(lifecycle.comments)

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
        self.assertIn("'project-poll'", workflow)
        self.assertIn("cancel-in-progress: false", workflow)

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
             2: {"Status": "Todo", "Decision": "Todo"}},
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

        lifecycle.handle_closed(1)

        self.assertEqual(api.issue_state, "open")
        self.assertEqual(api.values, {"Status": "Todo", "Decision": "Todo"})
        self.assertEqual([mutation["fieldId"] for mutation in api.mutations],
                         ["decision-field", "status-field"])
        self.assertEqual(len(api.comments), 1)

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


if __name__ == "__main__":
    unittest.main()
