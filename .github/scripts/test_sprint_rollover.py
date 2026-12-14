import copy
import os
import re
import sys
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from board_lifecycle import GitHubAPIError
from sprint_rollover import (
    Iteration,
    RolloverBlocked,
    SprintRollover,
    capacity_override_for_event,
    classify_item,
    choose_capacity,
    parse_capacity_override,
    parse_record_marker,
    next_iteration_title,
    plan_distribution,
    sort_review_order,
    validate_successor,
)


def iteration(identifier, title, start, duration=7):
    return {"id": identifier, "title": title, "startDate": start, "duration": duration}


def project_item(identifier, number, state, status, sprint_id, sprint_title, *, archived=False,
                 decision="Todo", sp=3, review_order=None):
    values = [
        {"iterationId": sprint_id, "title": sprint_title,
         "field": {"id": "sprint-field", "name": "sprint"}},
    ]
    if status is not None:
        values.append({"name": status, "field": {"id": "status-field", "name": "Status"}})
    values.append({"name": decision, "field": {"id": "decision-field", "name": "Decision"}})
    if sp is not None:
        values.append({"number": sp, "field": {"id": "sp-field", "name": "SP"}})
    if review_order is not None:
        values.append({"number": review_order, "field": {"id": "review-order-field", "name": "review-order"}})
    return {
        "id": identifier,
        "isArchived": archived,
        "content": {"__typename": "Issue", "number": number, "title": f"Issue {number}",
                    "state": state, "repository": {"nameWithOwner": "M0G3K0/image-to-3d-app"}},
        "fieldValues": {"nodes": values},
    }


class FakeAPI:
    def __init__(self, items=None, *, target_exists=False):
        self.iterations = [
            iteration("it-001", "ITM-001", "2026-11-30", 7),
            iteration("it-002", "ITM-002", "2026-12-07", 7),
        ]
        if target_exists:
            self.iterations.append(iteration("it-003", "ITM-003", "2026-12-14", 7))
        self.items = {item["id"]: copy.deepcopy(item) for item in (items or [])}
        self.comments = []
        self.next_comment_id = 1000
        self.mutations = []
        self.fail_after_move_once = False
        self.project_pages = None
        self.comment_pages = None
        self.project_items_reads = 0
        self.change_state_on_project_read = None
        self.change_status_on_project_read = None
        self.record_updates = []

    @staticmethod
    def _field_values(raw):
        return raw.get("fieldValues", {}).get("nodes", [])

    def graphql(self, query, variables, project=False):
        if query == SprintRollover.PROJECT_QUERY:
            configuration = {
                "startDate": self.iterations[0]["startDate"], "duration": 7,
                "completedIterations": [], "iterations": copy.deepcopy(self.iterations),
            }
            return {"node": {"id": "project-id", "fields": {"nodes": [
                {"__typename": "ProjectV2IterationField", "id": "sprint-field", "name": "sprint",
                 "configuration": configuration},
                {"__typename": "ProjectV2SingleSelectField", "id": "status-field", "name": "Status",
                 "options": [{"id": "todo", "name": "Todo"}, {"id": "done", "name": "Done"}]},
                {"__typename": "ProjectV2SingleSelectField", "id": "decision-field", "name": "Decision",
                 "dataType": "SINGLE_SELECT",
                 "options": [{"id": value.casefold().replace(" ", "-"), "name": value}
                             for value in ("Todo", "In review", "Done")]},
                {"__typename": "ProjectV2Field", "id": "sp-field", "name": "SP", "dataType": "NUMBER"},
                {"__typename": "ProjectV2Field", "id": "review-order-field", "name": "review-order", "dataType": "NUMBER"},
            ]}}}
        if query == SprintRollover.ITEMS_QUERY:
            self.project_items_reads += 1
            if self.project_items_reads == self.change_state_on_project_read:
                item = next(iter(self.items.values()))
                item["content"]["state"] = "CLOSED"
            if self.project_items_reads == self.change_status_on_project_read:
                item = next(iter(self.items.values()))
                for value in self._field_values(item):
                    if (value.get("field") or {}).get("id") == "status-field":
                        value["name"] = "In Progress"
            selects_project_id = bool(re.search(r"\.\.\. on ProjectV2\s*\{\s*id\s+items\(", query))
            pages = self.project_pages
            if pages is not None:
                cursor = variables.get("after")
                index = 0 if cursor is None else int(cursor)
                next_cursor = str(index + 1) if index + 1 < len(pages) else None
                return {"node": {**({"id": "project-id"} if selects_project_id else {}), "items": {
                    "nodes": copy.deepcopy(pages[index]),
                    "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor},
                }}}
            nodes = list(self.items.values())
            return {"node": {**({"id": "project-id"} if selects_project_id else {}), "items": {
                "nodes": copy.deepcopy(nodes), "pageInfo": {"hasNextPage": False, "endCursor": None},
            }}}
        if query == SprintRollover.ITEM_QUERY:
            item = self.items.get(variables["itemId"])
            return {"node": copy.deepcopy(item)}
        if query == SprintRollover.COMMENTS_QUERY:
            cursor = variables.get("after")
            if self.comment_pages is not None:
                index = 0 if cursor is None else int(cursor)
                next_cursor = str(index + 1) if index + 1 < len(self.comment_pages) else None
                return {"repository": {"issue": {"comments": {
                    "nodes": copy.deepcopy(self.comment_pages[index]),
                    "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor},
                }}}}
            return {"repository": {"issue": {"comments": {
                "nodes": copy.deepcopy(self.comments), "pageInfo": {"hasNextPage": False, "endCursor": None},
            }}}}
        if "updateProjectV2Field" in query:
            self.mutations.append(("iteration_config", variables))
            self.iterations = []
            for raw in copy.deepcopy(variables["configuration"]["iterations"]):
                raw.setdefault("id", f"new-{raw['title']}")
                self.iterations.append(raw)
            return {"updateProjectV2Field": {"projectV2Field": {"id": "sprint-field"}}}
        if "updateProjectV2ItemFieldValue" in query:
            self.mutations.append(("item_iteration", variables))
            item = self.items[variables["itemId"]]
            for value in self._field_values(item):
                if (value.get("field") or {}).get("id") == "sprint-field":
                    value["iterationId"] = variables["iterationId"]
                    value["title"] = next(x["title"] for x in self.iterations if x["id"] == variables["iterationId"])
            if self.fail_after_move_once:
                self.fail_after_move_once = False
                raise GitHubAPIError("simulated lost response after item update")
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": item["id"]}}}
        raise AssertionError(f"Unexpected GraphQL query: {query[:120]}")

    def rest(self, method, path, body=None):
        if method == "POST" and path.endswith("/issues/52/comments"):
            comment = {"id": self.next_comment_id, "databaseId": self.next_comment_id,
                       "body": body["body"], "author": {"login": "github-actions[bot]"}}
            self.next_comment_id += 1
            self.comments.append(comment)
            return comment
        if method == "PATCH" and "/issues/comments/" in path:
            self.record_updates.append((path, body["body"]))
            comment_id = int(path.rsplit("/", 1)[1])
            comment = next(item for item in self.comments if item["id"] == comment_id)
            comment["body"] = body["body"]
            return comment
        raise AssertionError((method, path, body))


def rollover(api):
    return SprintRollover(api, "M0G3K0/image-to-3d-app", "project-id")


class RolloverPolicyTests(unittest.TestCase):
    def test_four_issue_state_combinations(self):
        self.assertEqual(classify_item("CLOSED", "Done"), "keep")
        self.assertEqual(classify_item("OPEN", "Todo"), "move")
        self.assertEqual(classify_item("CLOSED", "Todo"), "conflict")
        self.assertEqual(classify_item("OPEN", "Done"), "conflict")

    def test_open_issue_with_unset_status_is_not_silently_left_behind(self):
        self.assertEqual(classify_item("OPEN", None), "move")

    def test_successor_gap_and_overlap_are_rejected(self):
        source = Iteration("a", "ITM-001", date(2026, 12, 1), 7)
        validate_successor(source, Iteration("b", "ITM-002", date(2026, 12, 8), 7))
        with self.assertRaisesRegex(RolloverBlocked, "空白"):
            validate_successor(source, Iteration("b", "ITM-002", date(2026, 12, 9), 7))
        with self.assertRaisesRegex(RolloverBlocked, "重複"):
            validate_successor(source, Iteration("b", "ITM-002", date(2026, 12, 7), 7))

    def test_next_iteration_title_preserves_prefix_and_width(self):
        self.assertEqual(next_iteration_title("ITM-009"), "ITM-010")
        with self.assertRaises(RolloverBlocked):
            next_iteration_title("Sprint ending")

    def test_capacity_uses_fallback_until_three_completed_records_exist(self):
        history = [{"consumed_sp": value} for value in (40, 70, 55, 99)]
        for count in range(3):
            capacity, source, recent = choose_capacity(history[:count])
            self.assertEqual(capacity, Decimal("50"))
            self.assertEqual(source, "provisional_50")
            self.assertEqual(len(recent), count)
        capacity, source, recent = choose_capacity(history)
        self.assertEqual(capacity, Decimal("74.66666666666666666666666667"))
        self.assertEqual(source, "moving_average_3")
        self.assertEqual([entry["consumed_sp"] for entry in recent], [70, 55, 99])

    def test_manual_capacity_override_can_be_zero(self):
        self.assertEqual(parse_capacity_override("0"), Decimal("0"))
        self.assertEqual(choose_capacity([{"consumed_sp": 10}], Decimal("0"))[:2],
                         (Decimal("0"), "manual_override"))
        with self.assertRaisesRegex(ValueError, "0以上"):
            parse_capacity_override("-1")
        with self.assertRaisesRegex(ValueError, "workflow_dispatch"):
            capacity_override_for_event("schedule", "45")
        self.assertEqual(capacity_override_for_event("workflow_dispatch", "45"), Decimal("45"))

    def test_consumed_sp_uses_only_ending_iteration_and_in_review_or_done(self):
        source = Iteration("source", "ITM-003", date(2026, 12, 14), 7)
        items = [
            {"number": 1, "iteration_id": "source", "decision": "In review", "story_points": 5,
             "content_type": "Issue"},
            {"number": 2, "iteration_id": "source", "decision": "Done", "story_points": 3,
             "content_type": "Issue"},
            {"number": 3, "iteration_id": "source", "decision": "Todo", "story_points": 8,
             "content_type": "Issue"},
            {"number": 4, "iteration_id": "later", "decision": "Done", "story_points": 13,
             "content_type": "Issue"},
            {"number": 5, "iteration_id": "source", "decision": "Done", "story_points": None,
             "content_type": "Issue"},
        ]
        result = SprintRollover.consumption_summary(source, items)
        self.assertEqual(result, {
            "consumed_sp": 8,
            "consumed_sp_issue_numbers": [1, 2, 5],
            "consumed_sp_count": 3,
            "consumed_sp_unestimated": 1,
        })

    def test_distribution_reorders_existing_target_and_moves_overflow_to_provisional(self):
        source = Iteration("source", "ITM-003", date(2026, 12, 14), 7)
        target = Iteration("target", "ITM-004", date(2026, 12, 21), 7)
        provisional = Iteration("provisional", "ITM-005", date(2026, 12, 28), 7)
        items = [
            {"id": "target-1", "number": 1, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "target", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 5, "review_order": 1},
            {"id": "source-2", "number": 2, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 3, "review_order": 2},
            {"id": "source-3", "number": 3, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 4, "review_order": 3},
            {"id": "provisional-4", "number": 4, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "provisional", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 2, "review_order": 4},
            {"id": "source-5", "number": 5, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": None, "review_order": None},
        ]
        plan = plan_distribution("source", target, provisional, items, Decimal("10"),
                                 "M0G3K0/image-to-3d-app")
        self.assertEqual(plan["distribution"]["next"]["issues"], [1, 2, 5])
        self.assertEqual(plan["distribution"]["next"]["sp"], 8)
        self.assertEqual(plan["distribution"]["next"]["unestimated"], 1)
        self.assertEqual(plan["distribution"]["provisional"]["issues"], [3, 4])
        self.assertEqual({(item["number"], item["target_title"]) for item in plan["planned_items"]},
                         {(2, "ITM-004"), (3, "ITM-005"), (5, "ITM-004")})

    def test_existing_next_sprint_issue_can_be_sent_to_provisional_after_reordering(self):
        source = Iteration("source", "ITM-003", date(2026, 12, 14), 7)
        target = Iteration("target", "ITM-004", date(2026, 12, 21), 7)
        provisional = Iteration("provisional", "ITM-005", date(2026, 12, 28), 7)
        items = [
            {"id": "source-first", "number": 1, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 5, "review_order": 1},
            {"id": "target-second", "number": 2, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "target", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 8, "review_order": 2},
        ]
        plan = plan_distribution("source", target, provisional, items, Decimal("10"),
                                 "M0G3K0/image-to-3d-app")
        self.assertEqual(plan["distribution"]["next"]["issues"], [1])
        self.assertEqual(plan["distribution"]["provisional"]["issues"], [2])
        self.assertEqual({(item["item_id"], item["target_title"]) for item in plan["planned_items"]}, {
            ("source-first", "ITM-004"), ("target-second", "ITM-005"),
        })

    def test_protected_work_is_always_next_and_can_exceed_capacity(self):
        source = Iteration("source", "ITM-003", date(2026, 12, 14), 7)
        target = Iteration("target", "ITM-004", date(2026, 12, 21), 7)
        provisional = Iteration("provisional", "ITM-005", date(2026, 12, 28), 7)
        items = [
            {"id": "started", "number": 1, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "In Progress",
             "decision": "Todo", "story_points": 30, "review_order": 2},
            {"id": "review", "number": 2, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "target", "state": "OPEN", "status": "Todo",
             "decision": "In review", "story_points": 25, "review_order": 1},
            {"id": "queued", "number": 3, "repository": "M0G3K0/image-to-3d-app",
             "content_type": "Issue", "iteration_id": "source", "state": "OPEN", "status": "Todo",
             "decision": "Todo", "story_points": 1, "review_order": 3},
        ]
        plan = plan_distribution("source", target, provisional, items, Decimal("50"),
                                 "M0G3K0/image-to-3d-app")
        self.assertEqual(plan["distribution"]["next"]["issues"], [1, 2])
        self.assertEqual(plan["distribution"]["next"]["sp"], 55)
        self.assertEqual(plan["distribution"]["provisional"]["issues"], [3])

    def test_foreign_unfinished_issue_in_reallocation_window_stops_before_omission(self):
        source = Iteration("source", "ITM-003", date(2026, 12, 14), 7)
        target = Iteration("target", "ITM-004", date(2026, 12, 21), 7)
        provisional = Iteration("provisional", "ITM-005", date(2026, 12, 28), 7)
        foreign = {
            "id": "foreign", "number": 7, "repository": "other/project", "content_type": "Issue",
            "iteration_id": "target", "state": "OPEN", "status": "Todo", "decision": "Todo",
            "story_points": 5, "review_order": 1,
        }
        plan = plan_distribution("source", target, provisional, [foreign], Decimal("50"),
                                 "M0G3K0/image-to-3d-app")
        self.assertEqual(len(plan["blockers"]), 1)
        self.assertIn("対象リポジトリ外", plan["blockers"][0])

    def test_review_order_unset_is_last_and_equal_values_use_issue_number(self):
        items = [
            {"number": 3, "review_order": 2},
            {"number": 2, "review_order": 2},
            {"number": 1, "review_order": None},
        ]
        self.assertEqual([item["number"] for item in sorted(items, key=sort_review_order)], [2, 3, 1])


class RolloverExecutionTests(unittest.TestCase):
    def test_item_pagination_reads_all_pages(self):
        api = FakeAPI()
        api.project_pages = [
            [project_item("a", 1, "OPEN", "Todo", "it-002", "ITM-002")],
            [project_item("b", 2, "OPEN", "In Progress", "it-002", "ITM-002")],
        ]
        job = rollover(api)
        job.load_configuration()
        items = job.project_items()
        self.assertEqual([item["number"] for item in items], [1, 2])

    def test_items_query_selects_project_id_before_validating_response(self):
        self.assertRegex(SprintRollover.ITEMS_QUERY, r"\.\.\. on ProjectV2\s*\{\s*id\s+items\(")

    def test_comment_pagination_reads_all_pages(self):
        api = FakeAPI()
        api.comment_pages = [[{"id": "node-1", "databaseId": 1, "body": "first"}],
                             [{"id": "node-2", "databaseId": 2, "body": "second"}]]
        self.assertEqual([c["body"] for c in rollover(api).issue_comments()], ["first", "second"])

    def test_apply_adds_iteration_and_preserves_existing_ids(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        job = rollover(api)
        job.run(apply=True, now=datetime(2026, 12, 15, 8, tzinfo=timezone.utc), trigger="workflow_dispatch")
        self.assertEqual([x["id"] for x in api.iterations],
                         ["it-001", "it-002", "new-ITM-003", "new-ITM-004"])
        self.assertEqual(api.items["i1"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-003")
        self.assertIn("既存イテレーションID保持: 確認済み", api.comments[0]["body"])
        self.assertIn("切り替えを完了した", api.comments[0]["body"])

    def test_done_closed_is_kept_and_open_non_done_is_moved(self):
        api = FakeAPI([
            project_item("closed", 1, "CLOSED", "Done", "it-002", "ITM-002"),
            project_item("open", 2, "OPEN", "In Progress", "it-002", "ITM-002"),
        ])
        rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="issues:closed")
        body = api.comments[0]["body"]
        self.assertIn("旧スプリントに残した Closed・Done: 1件", body)
        self.assertIn("実際に所属を変更したIssueの件数: 1件", body)
        self.assertIn("#2", body)
        self.assertEqual(api.items["closed"]["fieldValues"]["nodes"][0]["iterationId"], "it-002")
        self.assertEqual(api.items["open"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-003")
        for item in api.items.values():
            decision = next(value["name"] for value in item["fieldValues"]["nodes"]
                            if value.get("field", {}).get("id") == "decision-field")
            self.assertEqual(decision, "Todo")

    def test_machine_record_captures_consumption_and_allocation_basis(self):
        api = FakeAPI([
            project_item("done", 1, "CLOSED", "Done", "it-002", "ITM-002", decision="Done", sp=4),
            project_item("review", 2, "OPEN", "Todo", "it-002", "ITM-002", decision="In review", sp=6),
            project_item("todo", 3, "OPEN", "Todo", "it-002", "ITM-002", decision="Todo", sp=9),
        ])
        rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc),
                          trigger="workflow_dispatch")
        body = api.comments[0]["body"]
        marker = parse_record_marker(body)
        self.assertEqual(marker["consumed_sp"], 10)
        self.assertEqual(marker["consumed_sp_issue_numbers"], [1, 2])
        self.assertEqual(marker["capacity_sp"], 50)
        self.assertEqual(marker["capacity_source"], "provisional_50")
        self.assertEqual(marker["distribution"]["completed_remain"]["issues"], [1])
        self.assertEqual(marker["distribution"]["next"]["issues"], [2, 3])
        self.assertEqual(marker["distribution"]["provisional"]["issues"], [])
        for group in ("completed_remain", "next", "provisional"):
            self.assertEqual(set(marker["distribution"][group]), {"count", "sp", "unestimated", "issues"})
        self.assertIn("消化SP: 10 SP", body)
        self.assertIn("次のスプリント（ITM-003）", body)
        self.assertIn("仮置き（ITM-004）", body)

    def test_items_already_in_target_are_not_recorded_as_moved(self):
        existing = [
            project_item(f"item-{number}", number, "OPEN", "Todo", "it-003", "ITM-003")
            for number in range(20, 25)
        ]
        api = FakeAPI(existing, target_exists=True)
        job = rollover(api)
        planned_items = [
            {"item_id": f"item-{number}", "number": number}
            for number in range(20, 25)
        ]
        api.comments.append({
            "id": 42,
            "databaseId": 42,
            "author": {"login": "github-actions[bot]"},
            "body": job.marker_body({
                "version": 1,
                "state": "pending",
                "source_title": "ITM-002",
                "target_title": "ITM-003",
                "planned": [item["number"] for item in planned_items],
                "planned_items": planned_items,
                "moved": [],
                "kept": [],
            }),
        })

        job.run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="schedule")

        body = api.comments[0]["body"]
        self.assertIn("実際に所属を変更したIssueの件数: 0件", body)
        self.assertIn("実際に所属を変更したIssue: なし", body)
        self.assertFalse(any(mutation[0] == "item_iteration" for mutation in api.mutations))

    def test_same_number_in_another_repository_does_not_replace_target_item(self):
        foreign = project_item("foreign", 11, "OPEN", "Todo", "it-001", "ITM-001")
        foreign["content"]["repository"]["nameWithOwner"] = "other/project"
        target = project_item("target", 11, "OPEN", "Todo", "it-002", "ITM-002")
        api = FakeAPI([foreign, target])
        rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="issues:opened")
        self.assertEqual(api.items["foreign"]["fieldValues"]["nodes"][0]["iterationId"], "it-001")
        self.assertEqual(api.items["target"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-003")

    def test_bootstrap_transition_is_not_replayed(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-001", "ITM-001")])
        rollover(api).run(apply=True, now=datetime(2026, 12, 22, tzinfo=timezone.utc), trigger="schedule")
        self.assertEqual(api.items["i1"]["fieldValues"]["nodes"][0]["iterationId"], "it-001")
        self.assertFalse(any(m[0] == "item_iteration" for m in api.mutations))

    def test_untrusted_comment_cannot_mark_transition_complete(self):
        api = FakeAPI()
        api.comments.append({
            "id": 7, "databaseId": 7,
            "author": {"login": "random-collaborator"},
            "body": rollover(api).marker_body({
                "version": 1, "state": "complete", "source_title": "ITM-002",
                "target_title": "ITM-003",
            }),
        })
        automation = rollover(api)
        key = automation.transition_key("ITM-002", "ITM-003")
        self.assertNotIn(key, automation.completed_transitions(api.comments))
        self.assertNotIn(key, automation.records_by_transition(api.comments))

    def test_conflicting_state_stops_before_any_project_mutation_and_records_list(self):
        for number, state, status in ((2, "CLOSED", "Todo"), (3, "OPEN", "Done")):
            with self.subTest(state=state, status=status):
                api = FakeAPI([
                    project_item("move", 1, "OPEN", "Todo", "it-002", "ITM-002"),
                    project_item("mismatch", number, state, status, "it-002", "ITM-002"),
                ])
                with self.assertRaisesRegex(RolloverBlocked, "矛盾"):
                    rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="schedule")
                self.assertEqual(api.mutations, [])
                self.assertIn(f"#{number}", api.comments[0]["body"])
                self.assertIn("状態矛盾を検出", api.comments[0]["body"])

    def test_repeat_run_does_not_add_or_move_twice(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        job = rollover(api)
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        job.run(apply=True, now=now, trigger="issues:opened")
        first_mutation_count = len(api.mutations)
        first_comment_count = len(api.comments)
        job.run(apply=True, now=now, trigger="schedule")
        self.assertEqual(len(api.mutations), first_mutation_count)
        self.assertEqual(len(api.comments), first_comment_count)

    def test_retry_after_partial_item_failure_resumes_without_duplicate_iteration(self):
        api = FakeAPI([
            project_item("i1", 1, "OPEN", "Todo", "it-002", "ITM-002"),
            project_item("i2", 2, "OPEN", "Todo", "it-002", "ITM-002"),
        ])
        api.fail_after_move_once = True
        job = rollover(api)
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        with self.assertRaisesRegex(GitHubAPIError, "lost response"):
            job.run(apply=True, now=now, trigger="workflow_dispatch")
        self.assertEqual(len(api.iterations), 4)
        self.assertEqual(len(api.comments), 1)
        job.run(apply=True, now=now, trigger="schedule")
        self.assertEqual(len(api.iterations), 4)
        self.assertEqual(len([m for m in api.mutations if m[0] == "item_iteration"]), 2)
        self.assertIn("実際に所属を変更したIssueの件数: 2件", api.comments[0]["body"])
        self.assertIn("切り替えを完了した", api.comments[0]["body"])
        self.assertIn("#1, #2", api.comments[0]["body"])

    def test_legacy_pending_record_is_replanned_with_two_destinations(self):
        api = FakeAPI([
            project_item("source-1", 1, "OPEN", "Todo", "it-002", "ITM-002", sp=5, review_order=1),
            project_item("target-2", 2, "OPEN", "Todo", "it-003", "ITM-003", sp=8, review_order=2),
        ], target_exists=True)
        job = rollover(api)
        for index, end in enumerate(("2026-11-16", "2026-11-23", "2026-11-30")):
            api.comments.append({
                "id": 10 + index, "databaseId": 10 + index,
                "author": {"login": "github-actions[bot]"},
                "body": job.marker_body({
                    "version": 1, "state": "complete", "source_title": f"old-{index}",
                    "target_title": f"old-next-{index}", "source_end_exclusive": end,
                    "consumed_sp": 10,
                }),
            })
        api.comments.append({
            "id": 42, "databaseId": 42, "author": {"login": "github-actions[bot]"},
            "body": job.marker_body({
                "version": 1, "state": "pending", "source_title": "ITM-002",
                "target_title": "ITM-003", "planned": [1, 2],
                "planned_items": [
                    {"item_id": "source-1", "number": 1, "from_iteration_id": "it-002"},
                    {"item_id": "target-2", "number": 2, "from_iteration_id": "it-003"},
                ],
                "moved": [], "kept": [],
            }),
        })
        job.run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="schedule")
        marker = parse_record_marker(api.comments[-1]["body"])
        self.assertEqual(marker["capacity_sp"], 10)
        self.assertEqual(marker["distribution"]["next"]["issues"], [1])
        self.assertEqual(marker["distribution"]["provisional"]["issues"], [2])
        self.assertEqual(api.items["source-1"]["fieldValues"]["nodes"][0]["iterationId"], "it-003")
        self.assertEqual(api.items["target-2"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-004")

    def test_overdue_successor_periods_are_reconciled_sequentially(self):
        api = FakeAPI([project_item("i1", 1, "OPEN", "Todo", "it-002", "ITM-002")])
        api.iterations.append(iteration("it-003", "ITM-003", "2026-12-14", 7))
        rollover(api).run(apply=True, now=datetime(2026, 12, 22, tzinfo=timezone.utc), trigger="workflow_dispatch")
        titles = [item["title"] for item in api.iterations]
        self.assertEqual(titles, ["ITM-001", "ITM-002", "ITM-003", "ITM-004", "ITM-005"])
        self.assertEqual(api.items["i1"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-004")
        self.assertEqual(len(api.comments), 2)
        self.assertTrue(all("遅延:" in comment["body"] for comment in api.comments))

    def test_preview_does_not_mutate_project_or_post_record(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        rollover(api).run(apply=False, now=datetime(2026, 12, 15, tzinfo=timezone.utc), trigger="workflow_dispatch")
        self.assertEqual(api.mutations, [])
        self.assertEqual(api.comments, [])

    def test_preview_does_not_update_existing_record_when_state_changes_to_conflict(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        automation = rollover(api)
        comment_body = automation.marker_body({
            "version": 1, "state": "pending", "source_title": "ITM-002",
            "target_title": "ITM-003", "planned": [101], "moved": [], "kept": [],
        }) + "\n既存の途中記録"
        api.comments.append({"id": 42, "databaseId": 42, "author": {"login": "M0G3K0"},
                             "body": comment_body})
        api.change_state_on_project_read = 2
        with self.assertRaisesRegex(RolloverBlocked, "矛盾"):
            automation.run(apply=False, now=datetime(2026, 12, 15, tzinfo=timezone.utc),
                           trigger="workflow_dispatch")
        self.assertEqual(api.comments[0]["body"], comment_body)
        self.assertEqual(api.record_updates, [])
        self.assertEqual(api.mutations, [])

    def test_application_stops_before_mutation_when_allocation_input_changes(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        api.change_status_on_project_read = 2
        with self.assertRaisesRegex(RolloverBlocked, "割り当て根拠"):
            rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc),
                              trigger="workflow_dispatch")
        self.assertEqual(api.mutations, [])
        self.assertEqual(api.comments, [])

    def test_final_readback_blocks_when_allocation_input_changes_during_reallocation(self):
        api = FakeAPI([project_item("i1", 101, "OPEN", "Todo", "it-002", "ITM-002")])
        api.change_status_on_project_read = 3
        with self.assertRaisesRegex(RolloverBlocked, "付け替え中に振り分けの根拠が変わった"):
            rollover(api).run(apply=True, now=datetime(2026, 12, 15, tzinfo=timezone.utc),
                              trigger="workflow_dispatch")
        self.assertEqual(api.items["i1"]["fieldValues"]["nodes"][0]["iterationId"], "new-ITM-003")
        marker = parse_record_marker(api.comments[0]["body"])
        self.assertEqual(marker["state"], "blocked")
        self.assertIn("振り分けの根拠が変わった", api.comments[0]["body"])


class WorkflowWiringTests(unittest.TestCase):
    def test_manual_rollover_defaults_to_preview_and_serializes_rollover_only(self):
        workflow = (Path(__file__).parent.parent / "workflows" / "board-lifecycle.yml").read_text(encoding="utf-8")
        self.assertIn("apply_sprint_rollover:", workflow)
        self.assertIn("sprint_capacity_override:", workflow)
        self.assertIn("SPRINT_CAPACITY_OVERRIDE: ${{ inputs.sprint_capacity_override }}", workflow)
        self.assertIn("default: false", workflow)
        self.assertIn("group: board-sprint-rollover", workflow)
        self.assertNotIn("group: board-project-lifecycle-mutations", workflow)
        self.assertIn("github.event_name != 'workflow_dispatch' || inputs.apply_sprint_rollover", workflow)
        self.assertIn("github.event_name == 'schedule'", workflow)
        self.assertIn("github.event_name == 'issues'", workflow)
        self.assertIn("github.event_name == 'issue_comment'", workflow)
        self.assertIn("needs: [synchronize]", workflow)
        self.assertIn("PROJECTS_PAT が利用できないため、スプリント照合をスキップした。", workflow)


if __name__ == "__main__":
    unittest.main()
