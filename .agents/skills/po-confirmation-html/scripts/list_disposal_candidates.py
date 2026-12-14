#!/usr/bin/env python3
"""List local PO confirmation HTML copies for inventory; never delete files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


FILENAME_PATTERN = re.compile(
    r"^issue(?P<number>[1-9][0-9]*)-confirmation-(?P<created>\d{4}-\d{2}-\d{2})\.html$"
)
LEGACY_RULE_CUTOFF = datetime(2026, 12, 13, 18, 41, 37, tzinfo=timezone.utc)
MINIMUM_RETENTION_DAYS = 30


@dataclass(frozen=True)
class IssueState:
    state: str
    closed_at: date | None
    closed_before_rule: bool | None
    decision_status: str | None
    completion_record: bool | None
    closed_done_verified: bool | None


@dataclass(frozen=True)
class ScannedFile:
    name: str
    number: int | None
    category: str
    detail: str
    completion_record: str


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text)
        timestamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.astimezone(timezone.utc).date()
    except ValueError:
        return None


def _parse_closed_at(value: Any) -> tuple[date | None, bool | None]:
    """Return UTC calendar date and whether closure preceded the new rule."""
    if not isinstance(value, str) or not value.strip():
        return None, None
    text = value.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            closed_date = date.fromisoformat(text)
            # A date-only export on the merge date is treated conservatively as
            # pre-rule because its time cannot prove it was after the merge.
            closed_at = datetime.combine(closed_date, datetime.min.time(), tzinfo=timezone.utc)
        else:
            closed_at = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if closed_at.tzinfo is None:
                closed_at = closed_at.replace(tzinfo=timezone.utc)
            closed_at = closed_at.astimezone(timezone.utc)
            closed_date = closed_at.date()
        return closed_date, closed_at < LEGACY_RULE_CUTOFF
    except ValueError:
        return None, None


def load_issue_states(path: Path) -> dict[int, IssueState]:
    """Load normalized state data exported before running this offline tool.

    Expected JSON shape::

        {"issues": [{"number": 12, "state": "closed",
                     "closed_at": "2026-10-01T00:00:00Z",
                     "decision_status": "Done",
                     "completion_record": true,
                     "closed_done_verified": true}]}

    ``closed_done_verified`` is needed for copies whose Issue closed before the
    legacy-rule cutoff. It records a human's primary-source verification; the
    scanner does not infer historical state from the current decision value.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Issue状態JSONを読めない: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        raise ValueError('Issue状態JSONは {"issues": [...]} の形式にする')

    states: dict[int, IssueState] = {}
    for index, item in enumerate(data["issues"]):
        if not isinstance(item, dict):
            raise ValueError(f"issues[{index}] はオブジェクトにする")
        number = item.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(f"issues[{index}].number は正の整数にする")
        if number in states:
            raise ValueError(f"Issue #{number} がJSON内で重複している")

        completion_record = item.get("completion_record")
        if completion_record not in (True, False, None):
            raise ValueError(f"Issue #{number} の completion_record は true/false/null にする")
        historical = item.get("closed_done_verified")
        if historical not in (True, False, None):
            raise ValueError(f"Issue #{number} の closed_done_verified は true/false/null にする")

        closed_at, closed_before_rule = _parse_closed_at(item.get("closed_at"))
        states[number] = IssueState(
            state=str(item.get("state", "")).strip().lower(),
            closed_at=closed_at,
            closed_before_rule=closed_before_rule,
            decision_status=(
                str(item["decision_status"]).strip()
                if item.get("decision_status") is not None
                else None
            ),
            completion_record=completion_record,
            closed_done_verified=historical,
        )
    return states


def _completion_marker(value: bool | None) -> str:
    if value is True:
        return "あり"
    if value is False:
        return "なし"
    return "未確認"


def scan_folder(folder: Path, states: dict[int, IssueState], as_of: date) -> list[ScannedFile]:
    if not folder.is_dir():
        raise ValueError(f"作業フォルダが存在しない: {folder}")

    results: list[ScannedFile] = []
    for path in sorted(folder.iterdir(), key=lambda candidate: candidate.name.casefold()):
        if path.is_symlink() or not path.is_file():
            continue
        match = FILENAME_PATTERN.fullmatch(path.name)
        if match is None:
            results.append(ScannedFile(path.name, None, "out", "命名規則に合わない", "対象外"))
            continue
        try:
            date.fromisoformat(match.group("created"))
        except ValueError:
            results.append(ScannedFile(path.name, None, "out", "作成日が実在する日付ではない", "対象外"))
            continue

        number = int(match.group("number"))
        state = states.get(number)
        if state is None:
            results.append(ScannedFile(path.name, number, "retain", "Issue状態JSONに記録がない", "未確認"))
            continue
        marker = _completion_marker(state.completion_record)

        reasons: list[str] = []
        if state.state != "closed":
            reasons.append(f"Issueの現在状態が closed ではない（{state.state or '未確認'}）")
        if state.closed_at is None:
            reasons.append("最新のクローズ日がないか、日付を読めない")
        else:
            age_days = (as_of - state.closed_at).days
            if age_days < MINIMUM_RETENTION_DAYS:
                reasons.append(f"クローズ日から{age_days}日で、最低{MINIMUM_RETENTION_DAYS}日に達していない")
            if state.closed_before_rule is True and state.closed_done_verified is not True:
                reasons.append("PR #274のマージ前のクローズ時に判断状態がDoneだった一次資料を確認できない")
        if state.decision_status != "Done":
            reasons.append(f"現在の判断状態がDoneではない（{state.decision_status or '未確認'}）")

        if reasons:
            detail = "。".join(reasons)
            results.append(ScannedFile(path.name, number, "retain", detail, marker))
        else:
            age_days = (as_of - state.closed_at).days  # checked above
            detail = (
                f"最新クローズ日: {state.closed_at.isoformat()}、経過日数: {age_days}日。"
                "処分前に完了記録など既存条件を人が最終確認する"
            )
            results.append(ScannedFile(path.name, number, "candidate", detail, marker))
    return results


def render_markdown(results: list[ScannedFile], as_of: date) -> str:
    def cell(value: str) -> str:
        return value.replace("|", "\\|").replace("\n", " ")

    groups = [
        ("candidate", "処分候補"),
        ("retain", "保持継続（理由つき）"),
        ("out", "対象外（命名規則に合わないもの）"),
    ]
    lines = [
        f"基準日: {as_of.isoformat()}",
        "この一覧は候補の抽出結果であり、ファイルは削除していない。削除前に正本の条件と一次資料を人が確認する。",
    ]
    for key, title in groups:
        lines.extend(["", f"## {title}"])
        items = [result for result in results if result.category == key]
        if not items:
            lines.append("- なし")
            continue
        if key == "out":
            lines.extend(f"- `{cell(item.name)}` — {item.detail}" for item in items)
            continue
        lines.extend(["", "| Issue | 作業コピー | 判定情報 |", "| --- | --- | --- |"])
        for item in items:
            issue = f"#{item.number}" if item.number is not None else "—"
            info = item.detail
            if key != "out":
                info += f"。完了記録: {item.completion_record}"
            lines.append(f"| {issue} | `{cell(item.name)}` | {cell(info)} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="確認HTMLのローカル作業コピーを分類してMarkdown一覧を出力する（削除はしない）"
    )
    parser.add_argument("--work-dir", required=True, type=Path, help="po-review-html/ のパス")
    parser.add_argument("--issue-states", required=True, type=Path, help="事前に書き出したIssue状態JSON")
    parser.add_argument("--as-of", required=True, help="基準日（YYYY-MM-DD）")
    args = parser.parse_args(argv)

    as_of = _parse_date(args.as_of)
    if as_of is None or args.as_of != as_of.isoformat():
        parser.error("--as-of は YYYY-MM-DD 形式で指定する")
    try:
        states = load_issue_states(args.issue_states)
        results = scan_folder(args.work_dir, states, as_of)
    except ValueError as exc:
        parser.error(str(exc))
    sys.stdout.write(render_markdown(results, as_of))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
