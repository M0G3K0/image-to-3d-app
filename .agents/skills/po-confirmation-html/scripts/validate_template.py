#!/usr/bin/env python3
"""Check the structure and links in a PO-facing completion report."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path


OPENING_SECTIONS = [
    ("background", "背景"),
    ("purpose", "目的"),
    ("work-done", "やったこと"),
    ("completion-evidence", "完了の根拠"),
]
DETAIL_SECTIONS = [
    ("evidence-details", "証跡"),
    ("supplemental-info", "補足情報"),
]
BANNED_WORDS = re.compile(
    r"など|等|所定の|N個|言い戻し検定|接続モック|文書CI|回帰テスト|地図"
)
BANNED_REFERENCES = re.compile(
    r"上記|前述|上述|前項|前者|後者|先ほど|前の(?:節|項|欄)"
)
AI_DONE_CLAIMS = re.compile(r"Codex.{0,12}(?:Doneにできる|Doneにしてよい|完了にできる|完了にしてよい)")


def normalize(value: str) -> str:
    return " ".join(value.split())


class ReportParser(HTMLParser):
    """Collect structure that can be checked without judging the writing."""

    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.body_attrs: dict[str, str | None] = {}
        self.ids: list[str] = []
        self.internal_links: list[str] = []
        self.image_alts: list[str | None] = []
        self.sections: list[tuple[str | None, str]] = []
        self.section_stack: list[dict[str, str | None]] = []
        self.section_text: dict[str, list[str]] = {}
        self.current_heading: list[str] | None = None
        self.heading_section_id: str | None = None
        self.h1_parts: list[str] = []
        self.h1_count = 0
        self.h1_active = False
        self.opening_seen_after_title = False
        self.evidence_index_links: list[str] = []
        self.action_section_ids: list[str | None] = []
        self.action_text: list[str] = []
        self.action_active = False
        self.action_tag: str | None = None
        self.work_item_text: list[list[str]] = []
        self.current_work_item: list[str] | None = None
        self.visible_text: list[str] = []
        self.issue_title_text: list[str] = []
        self.issue_title_active = False
        self.issue_titles: list[str] = []
        self.forbidden_elements: list[str] = []

    @property
    def current_section_id(self) -> str | None:
        return self.section_stack[-1]["id"] if self.section_stack else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "body":
            self.body_attrs = attributes
        identifier = attributes.get("id")
        if identifier:
            self.ids.append(str(identifier))
        if tag == "section":
            if not self.section_stack:
                self.opening_seen_after_title = self.h1_count > 0
            self.section_stack.append({"id": identifier, "heading": None})
        if tag == "h1":
            self.h1_count += 1
            self.h1_parts = []
            self.h1_active = True
        elif tag == "h2":
            self.current_heading = []
            self.heading_section_id = self.current_section_id
        elif tag == "a":
            href = attributes.get("href") or ""
            if href.startswith("#"):
                target = href[1:]
                self.internal_links.append(target)
                if self.current_section_id == "completion-evidence":
                    self.evidence_index_links.append(target)
        elif tag == "img":
            self.image_alts.append(attributes.get("alt"))
        elif tag == "details" or tag == "summary":
            self.forbidden_elements.append(tag)
        if identifier == "actions":
            self.action_active = True
            self.action_tag = tag
            self.action_section_ids.append(self.current_section_id)
            self.action_text = []
        if tag == "li" and self.current_section_id == "work-done":
            self.current_work_item = []
        if "issue-title" in (attributes.get("class") or "").split():
            self.issue_title_active = True
            self.issue_title_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1" and self.h1_active:
            self.h1_active = False
        elif tag == "h2" and self.current_heading is not None:
            heading = normalize("".join(self.current_heading))
            if self.section_stack:
                self.section_stack[-1]["heading"] = heading
                if len(self.section_stack) == 1:
                    self.sections.append((self.section_stack[-1]["id"], heading))
            self.current_heading = None
            self.heading_section_id = None
        if tag == "li" and self.current_work_item is not None:
            self.work_item_text.append(self.current_work_item)
            self.current_work_item = None
        if tag == "li" and self.issue_title_active:
            self.issue_titles.append(normalize("".join(self.issue_title_text)))
            self.issue_title_active = False
        if self.action_tag == tag:
            self.action_active = False
            self.action_tag = None
        if tag == "section" and self.section_stack:
            section = self.section_stack.pop()
            identifier = section["id"]
            if identifier:
                self.section_text.setdefault(identifier, [])
        if tag not in self.VOID_TAGS:
            # HTMLParser does not expose a DOM stack. This counter is only used
            # to keep malformed markup from crashing the structural checks.
            pass

    def handle_data(self, data: str) -> None:
        text = normalize(data)
        if not text:
            return
        if not self.issue_title_active:
            self.visible_text.append(text)
        for section in self.section_stack:
            identifier = section["id"]
            if identifier:
                self.section_text.setdefault(identifier, []).append(text)
        if self.h1_active:
            self.h1_parts.append(data)
        if self.current_heading is not None:
            self.current_heading.append(data)
        if self.action_active:
            self.action_text.append(data)
        if self.current_work_item is not None:
            self.current_work_item.append(data)
        if self.issue_title_active:
            self.issue_title_text.append(data)


class EvidenceCardParser(HTMLParser):
    """Read each evidence card's heading and its three labelled rows."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, object]] = []
        self.current_card: dict[str, object] | None = None
        self.capture: tuple[str, list[str]] | None = None
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "article" and "evidence-card" in classes:
            if self.current_card is not None:
                self.errors.append("証跡カードを入れ子にしない")
            self.current_card = {"heading_id": None, "heading": "", "labels": [], "values": 0, "record_links": 0, "tables": 0}
        if self.current_card is None:
            return
        if tag == "h3":
            self.capture = ("heading", [])
            self.current_card["heading_id"] = attributes.get("id")
        elif tag == "dt":
            self.capture = ("label", [])
        elif tag == "dd":
            self.current_card["values"] = int(self.current_card["values"]) + 1
            self.capture = ("value", [])
        elif tag == "table":
            self.current_card["tables"] = int(self.current_card["tables"]) + 1
        elif tag == "a" and self.capture is not None and self.capture[0] == "value":
            # Only links inside the row labelled 記録 count as primary-source links.
            if self.current_card.get("labels") and self.current_card["labels"][-1] == "記録":
                self.current_card["record_links"] = int(self.current_card["record_links"]) + 1

    def handle_endtag(self, tag: str) -> None:
        if self.current_card is None:
            return
        expected = {"h3": "heading", "dt": "label", "dd": "value"}
        if tag in expected and self.capture is not None and self.capture[0] == expected[tag]:
            kind, parts = self.capture
            value = normalize("".join(parts))
            if kind == "heading":
                self.current_card["heading"] = value
            elif kind == "label":
                labels = self.current_card["labels"]
                assert isinstance(labels, list)
                labels.append(value)
            self.capture = None
        elif tag == "article":
            card = self.current_card
            labels = card["labels"]
            assert isinstance(labels, list)
            if not card["heading_id"] or not card["heading"]:
                self.errors.append("証跡カードにidつきの見出しがない")
            if labels != ["やり方", "結果", "記録"] or int(card["values"]) != 3:
                self.errors.append("証跡カードは「やり方・結果・記録」の3行にする")
            if int(card["record_links"]) < 1:
                self.errors.append("証跡カードの記録行に根拠リンクがない")
            if int(card["tables"]):
                self.errors.append("証跡カードに長い表を入れない")
            self.cards.append(card)
            self.current_card = None

    def handle_data(self, data: str) -> None:
        if self.capture is not None:
            self.capture[1].append(data)


def validate_structure(source: str) -> tuple[list[str], list[str]]:
    report = ReportParser()
    report.feed(source)
    errors: list[str] = []
    warnings: list[str] = []

    kind = report.body_attrs.get("data-report-kind")
    action_needed = report.body_attrs.get("data-action-needed")
    if kind not in {"completion", "milestone", "decision"}:
        errors.append("bodyのdata-report-kindはcompletion・milestone・decisionのいずれか")
    if action_needed not in {"true", "false"}:
        errors.append("bodyのdata-action-neededはtrueまたはfalse")
    if "viewport" not in source.lower() or "width=device-width" not in source.lower():
        errors.append("viewport metaがない")

    ids = set(report.ids)
    for target in report.internal_links:
        if target not in ids:
            errors.append(f"内部リンクの参照先がない: #{target}")
    duplicates = [identifier for identifier, count in Counter(report.ids).items() if count > 1]
    if duplicates:
        errors.append("idが重複している: " + ", ".join(sorted(duplicates)))
    if any(alt is None or not normalize(alt) for alt in report.image_alts):
        errors.append("altがない、または空の画像がある")
    if report.forbidden_elements:
        errors.append("details・summaryで内容を隠さない")

    if kind == "completion":
        expected_sections = OPENING_SECTIONS + DETAIL_SECTIONS
        actual_first = report.sections[:len(OPENING_SECTIONS)]
        if actual_first != OPENING_SECTIONS:
            errors.append("タイトル直下の4区分が、背景・目的・やったこと・完了の根拠の順ではない")
        if report.sections[len(OPENING_SECTIONS):] != DETAIL_SECTIONS:
            errors.append("証跡と補足情報の区分が不足、重複、または順不同")
        if report.h1_count != 1 or not normalize("".join(report.h1_parts)):
            errors.append("正式タイトルの見出しh1が1つない")
        if not report.opening_seen_after_title:
            errors.append("4つの冒頭区分がタイトルより後にない")
        background = normalize("".join(report.section_text.get("background", [])))
        if background.count("。") != 2:
            errors.append("背景は本質と具体的な課題を2文で書く")
        purpose = normalize("".join(report.section_text.get("purpose", [])))
        if not purpose or "{{" in purpose or not report.issue_titles or any(not title for title in report.issue_titles):
            errors.append("目的区分に各Issueの正式タイトルがない")
        issue_numbers = set(re.findall(r"#\d+", normalize("".join(report.h1_parts))))
        if not issue_numbers or len(issue_numbers) != len(report.issue_titles):
            errors.append("正式タイトル見出しのIssue番号とIssueごとの正式タイトル数が合わない")
        work_items = [normalize("".join(parts)) for parts in report.work_item_text]
        if not work_items:
            errors.append("やったことの項目がない")
        for item in work_items:
            if item.count("。") != 1 or not (20 <= len(item) <= 100):
                errors.append("やったことは変更ごとに20〜100字の1文で書く")
                break
        if any(BANNED_WORDS.search(item) for item in [background, *work_items]):
            errors.append("冒頭に内輪の言葉または曖昧な省略表現がある")
        visible = " ".join(report.visible_text)
        if AI_DONE_CLAIMS.search(visible):
            errors.append("AIによるDone可否の結論案を載せない")
        if report.ids.count("actions") > 1:
            errors.append("行動欄id=actionsが重複している")
        has_action = report.ids.count("actions") == 1
        if action_needed == "true" and not has_action:
            errors.append("特別なPOの行動を求める設定だが行動欄がない")
        if action_needed == "false" and has_action:
            errors.append("標準のDone判断だけなのに行動欄がある")
        if has_action and "completion-evidence" not in report.action_section_ids:
            errors.append("行動欄は完了の根拠の中に置く")
        if has_action and "あなたがすること" not in normalize("".join(report.action_text)):
            errors.append("行動欄の見出しがない")

        expected_sections = OPENING_SECTIONS + DETAIL_SECTIONS
        if report.sections != expected_sections:
            errors.append("完了確認の区分が必須の6つと一致しない")
        if not report.evidence_index_links:
            errors.append("完了の根拠に証跡カードへのリンクがない")
        card_parser = EvidenceCardParser()
        card_parser.feed(source)
        card_heading_ids = [card["heading_id"] for card in card_parser.cards]
        if report.evidence_index_links != card_heading_ids:
            errors.append("完了の根拠と証跡カードが1対1で対応していない")
        errors.extend(card_parser.errors)

        full_text = " ".join(report.visible_text)
        if BANNED_WORDS.search(full_text):
            errors.append("内輪の言葉または曖昧な省略表現がある")
        if BANNED_REFERENCES.search(full_text):
            errors.append("離れた箇所を指す省略表現がある")
        if "id=\"overall-picture\"" in source or "成果物の全体像" in full_text or "総合結論" in full_text:
            errors.append("廃止した要約区分が残っている")
    elif kind == "milestone":
        has_action = report.ids.count("actions") == 1
        if not has_action:
            errors.append("節目報告には行動欄を残す")
    elif kind == "decision" and action_needed == "true" and report.ids.count("actions") != 1:
        errors.append("POの行動を求める設定だが行動欄がない")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html_file", type=Path, help="HTML report to check")
    args = parser.parse_args()
    try:
        source = args.html_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"検査対象を読めない: {error}", file=sys.stderr)
        return 2

    errors, warnings = validate_structure(source)
    if errors:
        print("構造検査に失敗:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        for warning in warnings:
            print(f"警告: {warning}", file=sys.stderr)
        return 1
    print(f"4つの冒頭区分、証跡カードの3行、リンク、画像altを確認: {args.html_file}")
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
