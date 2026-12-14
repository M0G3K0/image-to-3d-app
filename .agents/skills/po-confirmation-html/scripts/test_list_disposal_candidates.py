from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from list_disposal_candidates import load_issue_states, render_markdown, scan_folder


class DisposalCandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "po-review-html"
        self.folder.mkdir()
        self.json_path = self.root / "issue-states.json"

    def make_files(self) -> None:
        names = [
            "issue10-confirmation-2026-12-14.html",
            "issue11-confirmation-2026-01-01.html",
            "issue12-confirmation-2026-01-03.html",
            "issue13-confirmation-2026-01-01.html",
            "issue14-confirmation-2026-01-01.html",
            "issue15-confirmation-2026-01-01.html",
            "issue16-confirmation-2026-01-01.html",
            "not-an-issue.html",
            "issue18-confirmation-2026-99-99.html",
        ]
        for name in names:
            (self.folder / name).write_text("temporary", encoding="utf-8")

    def make_json(self) -> None:
        self.json_path.write_text(
            json.dumps(
                {
                    "issues": [
                        {"number": 10, "state": "closed", "closed_at": "2026-01-01T08:30:00Z", "decision_status": "Done", "completion_record": True, "closed_done_verified": True},
                        {"number": 11, "state": "closed", "closed_at": "2026-12-01", "decision_status": "Done", "completion_record": False},
                        {"number": 12, "state": "closed", "closed_at": "2026-01-03", "decision_status": "Done", "completion_record": None, "closed_done_verified": True},
                        {"number": 13, "state": "open", "closed_at": "2025-01-01", "decision_status": "Todo", "completion_record": False},
                        {"number": 14, "state": "closed", "closed_at": "2025-01-01", "decision_status": "Todo", "completion_record": True, "closed_done_verified": True},
                        {"number": 15, "state": "closed", "closed_at": "2025-01-01", "decision_status": "Done", "completion_record": True, "closed_done_verified": False},
                    ]
                }
            ),
            encoding="utf-8",
        )

    def test_three_sections_use_closed_date_and_reference_date_not_filename_date(self) -> None:
        self.make_files()
        self.make_json()
        states = load_issue_states(self.json_path)

        # At this shifted reference date, #10 is old enough; #11 is only 13 days old.
        result = scan_folder(self.folder, states, date(2026, 12, 14))
        markdown = render_markdown(result, date(2026, 12, 14))

        self.assertIn("## 処分候補", markdown)
        self.assertIn("#10", markdown)
        self.assertIn("最新クローズ日: 2026-01-01", markdown)
        self.assertIn("完了記録: あり", markdown)
        self.assertIn("## 保持継続（理由つき）", markdown)
        self.assertIn("#11", markdown)
        self.assertIn("最低30日に達していない", markdown)
        self.assertIn("#13", markdown)
        self.assertIn("PR #274のマージ前", markdown)
        self.assertIn("## 対象外（命名規則に合わないもの）", markdown)
        self.assertIn("not-an-issue.html", markdown)
        self.assertIn("issue18-confirmation-2026-99-99.html", markdown)
        self.assertIn("#12", markdown)
        self.assertIn("完了記録: 未確認", markdown)
        # A listed candidate is not deleted by the scanner.
        self.assertTrue((self.folder / "issue10-confirmation-2026-12-14.html").exists())

    def test_reference_date_shift_changes_retention_classification(self) -> None:
        self.make_files()
        self.make_json()
        states = load_issue_states(self.json_path)

        before = scan_folder(self.folder, states, date(2026, 1, 30))
        after = scan_folder(self.folder, states, date(2026, 1, 31))
        before_item = next(item for item in before if item.number == 10)
        after_item = next(item for item in after if item.number == 10)

        self.assertEqual(before_item.category, "retain")
        self.assertEqual(after_item.category, "candidate")

    def test_missing_issue_state_is_retained_for_review(self) -> None:
        self.make_files()
        self.make_json()
        states = load_issue_states(self.json_path)
        item = next(item for item in scan_folder(self.folder, states, date(2026, 12, 14)) if item.number == 16)
        self.assertEqual(item.category, "retain")
        self.assertIn("JSONに記録がない", item.detail)

    def test_legacy_rule_cutoff_uses_pr_merge_timestamp(self) -> None:
        (self.folder / "issue17-confirmation-2026-12-14.html").write_text("temporary", encoding="utf-8")
        self.json_path.write_text(
            json.dumps(
                {
                    "issues": [
                        {"number": 17, "state": "closed", "closed_at": "2026-12-13T18:41:36Z", "decision_status": "Done", "completion_record": False, "closed_done_verified": False}
                    ]
                }
            ),
            encoding="utf-8",
        )
        states = load_issue_states(self.json_path)
        held = scan_folder(self.folder, states, date(2027, 1, 20))[0]
        self.assertEqual(held.category, "retain")

        self.json_path.write_text(
            json.dumps(
                {
                    "issues": [
                        {"number": 17, "state": "closed", "closed_at": "2026-12-13T18:41:37Z", "decision_status": "Done", "completion_record": False}
                    ]
                }
            ),
            encoding="utf-8",
        )
        states = load_issue_states(self.json_path)
        candidate = scan_folder(self.folder, states, date(2027, 1, 20))[0]
        self.assertEqual(candidate.category, "candidate")
        self.assertEqual(candidate.completion_record, "なし")

    def test_duplicate_issue_entries_are_rejected(self) -> None:
        self.json_path.write_text('{"issues":[{"number":1},{"number":1}]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重複"):
            load_issue_states(self.json_path)


if __name__ == "__main__":
    unittest.main()
