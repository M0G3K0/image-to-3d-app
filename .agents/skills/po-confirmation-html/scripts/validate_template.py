#!/usr/bin/env python3
"""Check the structure and required safeguards in a PO-facing HTML report."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


OPENING_SECTIONS = [
    ("background", "背景"),
    ("purpose", "目的"),
    ("work-done", "やったこと"),
    ("completion-evidence", "完了の根拠"),
]
DETAIL_SECTIONS = [("evidence-details", "証跡"), ("supplemental-info", "補足情報")]
CANONICAL_GITHUB_HOST = "github.com"
CANONICAL_GITHUB_OWNER = "M0G3K0"
CANONICAL_REPOSITORY = "image-to-3d-app"
MAX_EVIDENCE_ROW_CHARS = 180
VALID_REQUIREMENT_DISPOSITIONS = {
    "implemented", "changed", "removed", "out-of-scope", "pending", "not-applicable"
}
VALID_PO_FEEDBACK_DECISIONS = {"pending", "accepted_by_po", "rejected_by_po"}
BANNED_WORDS = re.compile(
    r"など|等|所定の|N個|言い戻し検定|接続モック|文書CI|回帰テスト|地図"
)
BANNED_REFERENCES = re.compile(
    r"上記|前述|上述|前項|前者|後者|先ほど|前の(?:節|項|欄)"
)
BANNED_STYLE = re.compile(
    r"(?:です|ます)(?=[。！？\s]|$)|(?<![たまんい])だ(?=[。！？\s:]|$|が|けど|けれど|と思う|と考える|といえる|と言える)"
)
AI_DONE_CLAIMS = re.compile(r"Codex.{0,12}(?:Doneにできる|Doneにしてよい|完了にできる|完了にしてよい)")


def normalize(value: str) -> str:
    return " ".join(value.split())


def issue_number_from_github_url(href: str) -> str | None:
    parsed = urlsplit(href)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.hostname != CANONICAL_GITHUB_HOST or len(parts) < 4:
        return None
    if parts[:3] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY, "issues"]:
        return None
    return parts[3] if parts[3].isdigit() else None


class ReportParser(HTMLParser):
    """Collect report structure and fields without judging prose meaning."""

    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.body_attrs: dict[str, str | None] = {}
        self.ids: list[str] = []
        self.id_attrs: dict[str, dict[str, str | None]] = {}
        self.id_text: dict[str, list[str]] = {}
        self.id_links: dict[str, list[str]] = {}
        self.all_links: list[str] = []
        self.internal_links: list[str] = []
        self.image_alts: list[str | None] = []
        self.sections: list[tuple[str | None, str]] = []
        self.section_stack: list[dict[str, str | None]] = []
        self.section_text: dict[str, list[str]] = {}
        self.current_heading: list[str] | None = None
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
        self.current_work_item: dict[str, object] | None = None
        self.issue_title_records: list[dict[str, object]] = []
        self.current_issue_title: dict[str, object] | None = None
        self.requirement_rows: list[dict[str, object]] = []
        self.current_requirement: dict[str, object] | None = None
        self.feedback_rows: list[dict[str, object]] = []
        self.current_feedback: dict[str, object] | None = None
        self.visible_text: list[str] = []
        self.element_stack: list[dict[str, str | None]] = []
        self.skip_text_depth = 0
        self.forbidden_elements: list[str] = []

    @property
    def current_section_id(self) -> str | None:
        return self.section_stack[-1]["id"] if self.section_stack else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        identifier = attributes.get("id")
        if tag == "body":
            self.body_attrs = attributes
        if identifier:
            self.ids.append(identifier)
            self.id_attrs[identifier] = attributes
            self.id_text[identifier] = []
            self.id_links[identifier] = []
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
        elif tag == "a":
            href = attributes.get("href") or ""
            self.all_links.append(href)
            for node in self.element_stack:
                node_id = node.get("id")
                if node_id:
                    self.id_links[node_id].append(href)
            if href.startswith("#"):
                target = href[1:]
                self.internal_links.append(target)
                if self.current_section_id == "completion-evidence":
                    self.evidence_index_links.append(target)
            if "issue-title" in classes:
                self.current_issue_title = {
                    "href": href,
                    "in_h1": self.h1_active,
                    "text": [],
                    "issue_number": attributes.get("data-issue-number"),
                }
            if self.current_feedback is not None:
                self.current_feedback["links"] = int(self.current_feedback["links"]) + 1
        elif tag == "img":
            self.image_alts.append(attributes.get("alt"))
        elif tag in {"details", "summary"}:
            self.forbidden_elements.append(tag)
        if identifier == "actions":
            self.action_active = True
            self.action_tag = tag
            self.action_section_ids.append(self.current_section_id)
            self.action_text = []
        if tag == "li" and "work-item" in classes:
            self.current_work_item = {"text": []}
        if tag == "li" and "issue-requirement" in classes:
            self.current_requirement = {
                "issue_number": attributes.get("data-issue-number"),
                "disposition": attributes.get("data-disposition"),
                "text": [],
                "section_id": self.current_section_id,
            }
        if tag == "li" and "feedback-finding" in classes:
            self.current_feedback = {
                "po_decision": attributes.get("data-po-decision"),
                "text": [],
                "links": 0,
            }
        if tag in {"style", "script"}:
            self.skip_text_depth += 1
        if tag not in self.VOID_TAGS:
            self.element_stack.append({"tag": tag, "id": identifier})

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
        if tag == "a" and self.current_issue_title is not None:
            self.current_issue_title["text"] = normalize("".join(self.current_issue_title["text"]))
            self.issue_title_records.append(self.current_issue_title)
            self.current_issue_title = None
        if tag == "li" and self.current_work_item is not None:
            parts = self.current_work_item["text"]
            assert isinstance(parts, list)
            self.work_item_text.append(parts)
            self.current_work_item = None
        if tag == "li" and self.current_requirement is not None:
            self.current_requirement["text"] = normalize("".join(self.current_requirement["text"]))
            self.requirement_rows.append(self.current_requirement)
            self.current_requirement = None
        if tag == "li" and self.current_feedback is not None:
            self.current_feedback["text"] = normalize("".join(self.current_feedback["text"]))
            self.feedback_rows.append(self.current_feedback)
            self.current_feedback = None
        if self.action_tag == tag:
            self.action_active = False
            self.action_tag = None
        if tag == "section" and self.section_stack:
            self.section_stack.pop()
        if tag in {"style", "script"} and self.skip_text_depth:
            self.skip_text_depth -= 1
        for index in range(len(self.element_stack) - 1, -1, -1):
            if self.element_stack[index]["tag"] == tag:
                del self.element_stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self.skip_text_depth:
            return
        text = normalize(data)
        if not text:
            return
        if self.current_issue_title is None:
            self.visible_text.append(text)
        for section in self.section_stack:
            identifier = section["id"]
            if identifier:
                self.section_text.setdefault(identifier, []).append(text)
        for node in self.element_stack:
            node_id = node.get("id")
            if node_id:
                self.id_text[node_id].append(text)
        if self.h1_active:
            self.h1_parts.append(data)
        if self.current_heading is not None:
            self.current_heading.append(data)
        if self.action_active:
            self.action_text.append(data)
        if self.current_work_item is not None:
            parts = self.current_work_item["text"]
            assert isinstance(parts, list)
            parts.append(data)
        if self.current_issue_title is not None:
            parts = self.current_issue_title["text"]
            assert isinstance(parts, list)
            parts.append(data)
        if self.current_requirement is not None:
            parts = self.current_requirement["text"]
            assert isinstance(parts, list)
            parts.append(data)
        if self.current_feedback is not None:
            parts = self.current_feedback["text"]
            assert isinstance(parts, list)
            parts.append(data)


class EvidenceCardParser(HTMLParser):
    """Read each evidence card's heading, labelled rows and visible text length."""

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
            self.current_card = {
                "heading_id": None, "heading": "", "labels": [], "values": 0,
                "row_lengths": [], "record_links": 0, "tables": 0,
            }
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
            labels = self.current_card["labels"]
            assert isinstance(labels, list)
            if labels and labels[-1] == "記録":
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
            else:
                lengths = self.current_card["row_lengths"]
                assert isinstance(lengths, list)
                lengths.append(len(value))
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
            lengths = card["row_lengths"]
            assert isinstance(lengths, list)
            if any(length > MAX_EVIDENCE_ROW_CHARS for length in lengths):
                self.errors.append(f"証跡カードの行が{MAX_EVIDENCE_ROW_CHARS}字を超えている")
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

    for href in report.all_links:
        parsed = urlsplit(href)
        if parsed.hostname == CANONICAL_GITHUB_HOST:
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            if parts[:2] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY]:
                errors.append(
                    f"GitHubのリンク先が正しい所有者・リポジトリではない: {href}"
                )

    if kind == "completion":
        expected_sections = OPENING_SECTIONS + DETAIL_SECTIONS
        if report.sections[:len(OPENING_SECTIONS)] != OPENING_SECTIONS:
            errors.append("タイトル直下の4区分が、背景・目的・やったこと・完了の根拠の順ではない")
        if report.sections[len(OPENING_SECTIONS):] != DETAIL_SECTIONS:
            errors.append("証跡と補足情報の区分が不足、重複、または順不同")
        if report.sections != expected_sections:
            errors.append("完了確認の区分が必須の6つと一致しない")
        if report.h1_count != 1 or not normalize("".join(report.h1_parts)):
            errors.append("正式タイトルの見出しh1が1つない")
        if not report.opening_seen_after_title:
            errors.append("4つの冒頭区分がタイトルより後にない")

        title_numbers: list[str] = []
        for title in report.issue_title_records:
            href = str(title["href"])
            issue_number = issue_number_from_github_url(href)
            if not title["in_h1"] or not normalize(str(title["text"])) or not issue_number:
                errors.append("各Issueの正式タイトルとリンクをh1の中に置く")
            else:
                title_numbers.append(issue_number)
        h1_numbers = re.findall(r"#(\d+)", normalize("".join(report.h1_parts)))
        if not title_numbers or len(title_numbers) != len(set(title_numbers)) or set(title_numbers) != set(h1_numbers):
            errors.append("h1内にある正式タイトルとIssue番号が一致しない")

        background = normalize("".join(report.section_text.get("background", [])))
        if background.count("。") != 2:
            errors.append("背景は人が大切にすることと今回の困りごとを2文で書く")
        purpose = normalize("".join(report.section_text.get("purpose", [])))
        if not purpose or "{{" in purpose:
            errors.append("目的区分に目的と今回の範囲がない")
        if "origin-issue" not in ids:
            errors.append("発端Issueまたは発端がない理由を明記する")
        else:
            origin_text = normalize("".join(report.id_text.get("origin-issue", [])))
            origin_state = report.id_attrs.get("origin-issue", {}).get("data-origin-state")
            origin_links = report.id_links.get("origin-issue", [])
            if not origin_text or (origin_state == "linked" and not any(issue_number_from_github_url(link) for link in origin_links)):
                errors.append("発端Issueをリンクするか、独立依頼であることを明記する")
            if origin_state not in {"linked", "none"}:
                errors.append("発端Issue欄にdata-origin-state=linkedまたはnoneが必要")
        if "pull-request-status" not in ids:
            errors.append("PRのマージ状態を明記する")
        else:
            pr_text = normalize("".join(report.id_text.get("pull-request-status", [])))
            if not pr_text or not re.search(r"未マージ|マージ済み|PRなし", pr_text):
                errors.append("PRの状態を未マージ・マージ済み・PRなしのいずれかで示す")
        if "out-of-scope" not in ids or not normalize("".join(report.id_text.get("out-of-scope", []))):
            errors.append("今回の対象外を具体的に書く。該当がなければ該当なしと書く")

        work_items = [normalize("".join(parts)) for parts in report.work_item_text]
        if not work_items:
            errors.append("やったことの項目がない")
        for item in work_items:
            if item.count("。") != 1 or not (20 <= len(item) <= 100):
                errors.append("やったことは変更ごとに20〜100字の1文で書く")
                break

        if "requirement-coverage" not in ids or not report.requirement_rows:
            errors.append("対象Issueの要件を一件ずつ扱いと理由に結びつける")
        requirement_numbers: list[str] = []
        for row in report.requirement_rows:
            issue_number = row.get("issue_number")
            disposition = row.get("disposition")
            row_text = normalize(str(row.get("text", "")))
            if row.get("section_id") != "work-done":
                errors.append("対象Issueの要件と扱いを「やったこと」に置く")
            if not issue_number or disposition not in VALID_REQUIREMENT_DISPOSITIONS or len(row_text) < 30:
                errors.append("要件ごとにIssue番号・扱い・理由を明記する")
            elif not re.search(rf"#{re.escape(str(issue_number))}(?!\d)", row_text):
                errors.append("要件の行に対応するIssue番号がない")
            else:
                requirement_numbers.append(str(issue_number))
        if set(requirement_numbers) != set(title_numbers):
            errors.append("h1の対象Issueすべてに要件の扱いが記録されていない")

        if BANNED_WORDS.search(" ".join(report.visible_text)):
            errors.append("内輪の言葉または曖昧な省略表現がある")
        if BANNED_REFERENCES.search(" ".join(report.visible_text)):
            errors.append("離れた箇所を指す省略表現がある")
        if BANNED_STYLE.search(" ".join(report.visible_text)):
            errors.append("文体は体言止め・動詞の常体・『である』にそろえる")
        if AI_DONE_CLAIMS.search(" ".join(report.visible_text)):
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

        if "feedback-findings" not in ids:
            errors.append("初見チェック・レビューの指摘を記録する欄がない")
        else:
            feedback_state = report.id_attrs.get("feedback-findings", {}).get("data-findings")
            feedback_text = normalize("".join(report.id_text.get("feedback-findings", [])))
            if feedback_state == "none":
                if "指摘なし" not in feedback_text or report.feedback_rows:
                    errors.append("指摘がない場合はその事実を明記する")
            elif feedback_state == "present":
                if not report.feedback_rows:
                    errors.append("指摘がある場合は一件ずつ記録する")
                for finding in report.feedback_rows:
                    if finding.get("po_decision") not in VALID_PO_FEEDBACK_DECISIONS:
                        errors.append("指摘の採否をAIが決めず、PO判断待ちかPOの判断済みかを示す")
                    if not finding.get("text") or int(finding.get("links", 0)) < 1:
                        errors.append("各指摘に内容と一次資料へのリンクを付ける")
            else:
                errors.append("feedback-findingsのdata-findingsはnoneまたはpresent")

        if not report.evidence_index_links:
            errors.append("完了の根拠に証跡カードへのリンクがない")
        card_parser = EvidenceCardParser()
        card_parser.feed(source)
        card_heading_ids = [card["heading_id"] for card in card_parser.cards]
        if report.evidence_index_links != card_heading_ids:
            errors.append("完了の根拠と証跡カードが1対1で対応していない")
        errors.extend(card_parser.errors)

        retired_section_ids = {"overall-picture", "overall-conclusion"}
        retired_section_headings = {"成果物の全体像", "総合結論"}
        if retired_section_ids.intersection(report.ids) or any(
            heading in retired_section_headings for _, heading in report.sections
        ):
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
    print(
        f"冒頭4区分、正式タイトル、要件の扱い、URL、証跡3行（各行{MAX_EVIDENCE_ROW_CHARS}字以内）を確認: {args.html_file}"
    )
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
