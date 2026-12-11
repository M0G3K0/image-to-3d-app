#!/usr/bin/env python3
"""Check the structure and required safeguards in a PO-facing HTML report."""

from __future__ import annotations

import argparse
import hashlib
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
MAX_OPENING_ITEMS = 7
MAX_OPENING_CHARS = 1200
MAX_SHORT_LINK_CHARS = 20
VALID_PROOF_KINDS = {"cause-analysis", "tests-ci", "regeneration-structure", "first-look", "visual-comparison", "other"}
OPENING_IMPLEMENTATION_TERMS = re.compile(r"data-[a-z][a-z0-9-]*|HTML属性|DOM|参照属性|同じ識別子")
COMPLETION_ACTION_WORDS = re.compile(r"(?:規則|検査|ひな形|スキル|テスト|仕組み).{0,12}(?:追加|修正|変更|実装|整備|削除|作成)(?:した|している|する)")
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


def is_primary_source_url(href: str) -> bool:
    """Accept only absolute direct links to primary GitHub records in this repo."""
    parsed = urlsplit(href)
    if parsed.scheme != "https" or parsed.hostname != CANONICAL_GITHUB_HOST:
        return False
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parts[:2] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY]:
        return False
    if len(parts) == 4 and parts[2] in {"issues", "pull"}:
        return parts[3].isdigit()
    if len(parts) == 4 and parts[2] == "commit":
        return bool(re.fullmatch(r"[0-9a-fA-F]{7,40}", parts[3]))
    if len(parts) == 5 and parts[2:4] == ["actions", "runs"]:
        return parts[4].isdigit()
    return False


def issue_number_from_primary_source_url(href: str) -> str | None:
    """Return the issue number for an Issue or its comment URL."""
    if not is_primary_source_url(href):
        return None
    parsed = urlsplit(href)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) == 4 and parts[2] == "issues":
        return parts[3]
    return None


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
        self.id_section: dict[str, str | None] = {}
        self.all_links: list[str] = []
        self.internal_links: list[str] = []
        self.image_alts: list[str | None] = []
        self.sections: list[tuple[str | None, str]] = []
        self.section_stack: list[dict[str, str | None]] = []
        self.section_text: dict[str, list[str]] = {}
        self.current_heading: list[str] | None = None
        self.h1_parts: list[str] = []
        self.h1_anchor_sequence: list[tuple[list[str], str]] = []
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
        if identifier:
            self.id_section[identifier] = self.current_section_id
        if tag == "h1":
            self.h1_count += 1
            self.h1_parts = []
            self.h1_active = True
        elif tag == "h2":
            self.current_heading = []
        elif tag == "a":
            href = attributes.get("href") or ""
            self.all_links.append(href)
            if self.h1_active:
                self.h1_anchor_sequence.append((classes, href))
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
            if self.current_requirement is not None:
                links = self.current_requirement["links"]
                assert isinstance(links, list)
                links.append(href)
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
                "id": identifier,
                "issue_number": attributes.get("data-issue-number"),
                "disposition": attributes.get("data-disposition"),
                "work_refs": (attributes.get("data-work-refs") or "").split(),
                "links": [],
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
                "row_lengths": [], "record_links": [], "tables": 0,
                "work_refs": [], "regression_key": None, "test_refs": [],
                "proof_kind": None,
            }
        if self.current_card is None:
            return
        if tag == "h3":
            self.capture = ("heading", [])
            self.current_card["heading_id"] = attributes.get("id")
            self.current_card["work_refs"] = (attributes.get("data-work-refs") or "").split()
            self.current_card["regression_key"] = attributes.get("data-regression-key")
            self.current_card["test_refs"] = (attributes.get("data-test-refs") or "").split()
            self.current_card["proof_kind"] = attributes.get("data-proof-kind")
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
                links = self.current_card["record_links"]
                assert isinstance(links, list)
                links.append(attributes.get("href") or "")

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
            record_links = card["record_links"]
            assert isinstance(record_links, list)
            if not record_links:
                self.errors.append("証跡カードの記録行に根拠リンクがない")
            elif any(not is_primary_source_url(str(href)) for href in record_links):
                self.errors.append("証跡カードの記録リンクは一次資料の絶対URLにする")
            if not card["proof_kind"]:
                self.errors.append("証跡カードに検証の種類を記録する")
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


class VisualAuditParser(HTMLParser):
    """Check embedded before/after evidence when the report changes appearance."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.visual_change: str | None = None
        self.card_depth = 0
        self.figure: dict[str, object] | None = None
        self.figures: list[dict[str, object]] = []
        self.capture_caption: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "body":
            self.visual_change = attributes.get("data-visual-change")
        elif tag == "article" and "evidence-card" in classes:
            self.card_depth += 1
        elif tag == "figure" and self.card_depth and attributes.get("data-visual-comparison") == "true":
            self.figure = {"images": [], "caption": []}
        elif tag == "img" and self.figure is not None:
            images = self.figure["images"]
            assert isinstance(images, list)
            images.append({"src": attributes.get("src") or "", "alt": attributes.get("alt") or ""})
        elif tag == "figcaption" and self.figure is not None:
            self.capture_caption = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "figcaption" and self.capture_caption is not None and self.figure is not None:
            self.figure["caption"] = self.capture_caption
            self.capture_caption = None
        elif tag == "figure" and self.figure is not None:
            self.figures.append(self.figure)
            self.figure = None
        elif tag == "article" and self.card_depth:
            self.card_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.capture_caption is not None:
            self.capture_caption.append(data)


class OpeningAuditParser(HTMLParser):
    """Check that the opening stays short and uses only its four simple sections."""

    INLINE_TAGS = {"a", "b", "em", "i", "span", "strong"}
    OPENING_TAGS = INLINE_TAGS | {"h2", "li", "p", "section", "ul"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section_stack: list[str | None] = []
        self.section_tags: dict[str, Counter[str]] = {}
        self.paragraph_counts: Counter[str] = Counter()
        self.work_items: list[dict[str, object]] = []
        self.completion_items: list[dict[str, object]] = []
        self.current_item: dict[str, object] | None = None
        self.current_item_kind: str | None = None
        self.current_anchor: dict[str, object] | None = None
        self.opening_text: list[str] = []
        self.h1_text: list[str] = []
        self.note_text: list[str] = []
        self.note_count = 0
        self.note_outside_section = False
        self.top_level_flow: list[tuple[str, str | None]] = []
        self.h1_active = False
        self.note_active = False
        self.errors: list[str] = []

    @property
    def current_section_id(self) -> str | None:
        return self.section_stack[-1] if self.section_stack else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        identifier = attributes.get("id")
        classes = (attributes.get("class") or "").split()
        if tag == "section":
            if not self.section_stack:
                self.top_level_flow.append(("section", identifier))
            elif self.current_section_id in {item[0] for item in OPENING_SECTIONS}:
                self.errors.append("冒頭4区分の中に別の区分を入れない")
            self.section_stack.append(identifier)
        section_id = self.current_section_id
        if section_id in {item[0] for item in OPENING_SECTIONS}:
            self.section_tags.setdefault(section_id, Counter())[tag] += 1
            is_opening_section_root = tag == "section" and identifier == section_id
            if not is_opening_section_root and tag not in self.OPENING_TAGS:
                self.errors.append("冒頭4区分に小見出しや別ブロックを入れない")
            if tag == "p" and section_id not in {"background", "purpose"}:
                if not (section_id == "completion-evidence" and identifier == "actions"):
                    self.errors.append("冒頭の段落は背景・目的か、必要なPO行動だけにする")
            if tag in {"ul", "li"} and section_id not in {"work-done", "completion-evidence"}:
                self.errors.append("冒頭の一覧はやったこと・完了の根拠だけに置く")
            if tag == "p":
                self.paragraph_counts[section_id] += 1
        if tag == "h1":
            self.h1_active = True
        if identifier == "opening-note":
            self.note_count += 1
            self.note_outside_section = not self.section_stack
            self.note_active = True
            if not self.section_stack:
                self.top_level_flow.append(("opening-note", identifier))
        if tag == "li" and section_id == "work-done" and "work-item" in classes:
            self.current_item_kind = "work"
            self.current_item = {
                "text": [], "plain": [], "links": [], "link_started": False,
                "text_after_link": False, "id": identifier,
                "purpose_refs": attributes.get("data-purpose-refs"),
            }
        elif tag == "li" and section_id == "completion-evidence":
            self.current_item_kind = "completion"
            self.current_item = {
                "text": [], "plain": [], "links": [], "link_started": False,
                "text_after_link": False, "id": identifier,
                "work_refs": attributes.get("data-work-refs"),
                "proof_kind": attributes.get("data-proof-kind"),
                "classes": classes,
            }
        elif tag == "a" and self.current_item is not None:
            self.current_anchor = {"href": attributes.get("href") or "", "text": []}
            self.current_item["link_started"] = True
            links = self.current_item["links"]
            assert isinstance(links, list)
            links.append(self.current_anchor)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1":
            self.h1_active = False
        if tag == "a" and self.current_anchor is not None:
            parts = self.current_anchor["text"]
            assert isinstance(parts, list)
            self.current_anchor["text"] = normalize("".join(parts))
            self.current_anchor = None
        if tag == "li" and self.current_item is not None:
            self.current_item["text"] = normalize("".join(self.current_item["text"]))
            self.current_item["plain"] = normalize("".join(self.current_item["plain"]))
            if self.current_item_kind == "work":
                self.work_items.append(self.current_item)
            else:
                self.completion_items.append(self.current_item)
            self.current_item = None
            self.current_item_kind = None
        if tag == "p" and self.note_active:
            self.note_active = False
        if tag == "section" and self.section_stack:
            self.section_stack.pop()

    def handle_data(self, data: str) -> None:
        if not data.strip():
            return
        section_id = self.current_section_id
        if self.h1_active:
            self.h1_text.append(data)
            self.opening_text.append(data)
        if section_id in {item[0] for item in OPENING_SECTIONS}:
            self.opening_text.append(data)
        if self.note_active:
            self.note_text.append(data)
            self.opening_text.append(data)
        if self.current_item is not None:
            text_parts = self.current_item["text"]
            assert isinstance(text_parts, list)
            text_parts.append(data)
            if self.current_anchor is not None:
                anchor_parts = self.current_anchor["text"]
                assert isinstance(anchor_parts, list)
                anchor_parts.append(data)
            else:
                plain_parts = self.current_item["plain"]
                assert isinstance(plain_parts, list)
                plain_parts.append(data)
                if self.current_item["link_started"]:
                    self.current_item["text_after_link"] = True


class LinkAuditParser(HTMLParser):
    """Reject bare issue/PR numbers and long links in visible report text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.current_anchor: dict[str, object] | None = None
        self.anchors: list[dict[str, object]] = []
        self.unlinked_numbers: list[str] = []
        self.h1_active = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "body":
            self.in_body = True
        elif tag == "h1":
            self.h1_active = True
        elif tag == "a":
            self.current_anchor = {
                "href": attributes.get("href") or "",
                "classes": (attributes.get("class") or "").split(),
                "text": [],
                "in_h1": self.h1_active,
            }

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.current_anchor is not None:
            parts = self.current_anchor["text"]
            assert isinstance(parts, list)
            self.current_anchor["text"] = normalize("".join(parts))
            self.anchors.append(self.current_anchor)
            self.current_anchor = None
        elif tag == "body":
            self.in_body = False
        elif tag == "h1":
            self.h1_active = False

    def handle_data(self, data: str) -> None:
        if not self.in_body:
            return
        if self.current_anchor is not None:
            parts = self.current_anchor["text"]
            assert isinstance(parts, list)
            parts.append(data)
        else:
            self.unlinked_numbers.extend(re.findall(r"#\d+", data))


def pull_number_from_github_url(href: str) -> str | None:
    parsed = urlsplit(href)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.hostname != CANONICAL_GITHUB_HOST or len(parts) < 4:
        return None
    if parts[:3] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY, "pull"]:
        return None
    return parts[3] if parts[3].isdigit() else None


def validate_evidence_index_item(item: dict[str, object], card_ids: set[str], label: str) -> list[str]:
    errors: list[str] = []
    links = item.get("links", [])
    assert isinstance(links, list)
    if not item.get("plain"):
        errors.append(f"{label}は説明を本文で書き、短い証跡リンクを末尾に置く")
    if len(links) != 1:
        errors.append(f"{label}は証跡カードへの短いリンクを1つ置く")
        return errors
    link = links[0]
    assert isinstance(link, dict)
    href = str(link.get("href", ""))
    text = str(link.get("text", ""))
    if href not in {f"#{card_id}" for card_id in card_ids}:
        errors.append(f"{label}のリンク先が証跡カードではない")
    if not re.fullmatch(r"\[?証跡\d+\]?", text):
        errors.append(f"{label}のリンク文字は「証跡」と番号だけにする")
    if item.get("text_after_link"):
        errors.append(f"{label}の短い証跡リンクを文末に置く")
    return errors


def validate_causal_chain(
    report: ReportParser,
    opening: OpeningAuditParser,
    evidence_cards: list[dict[str, object]],
    expected_origin_sources: dict[str, str] | None = None,
) -> list[str]:
    """Check recorded links from background problems through purpose, work, and evidence."""
    errors: list[str] = []
    problem_nodes = {
        identifier: attrs
        for identifier, attrs in report.id_attrs.items()
        if attrs.get("data-chain-problem") == "true"
    }
    purpose_nodes = {
        identifier: attrs
        for identifier, attrs in report.id_attrs.items()
        if attrs.get("data-chain-purpose") == "true"
    }
    work_nodes = {
        str(item.get("id")): item for item in opening.work_items if item.get("id")
    }
    completion_nodes = {
        str(item.get("id")): item for item in opening.completion_items if item.get("id")
    }
    cards_by_id = {
        str(card.get("heading_id")): card
        for card in evidence_cards
        if card.get("heading_id")
    }

    if not problem_nodes or not purpose_nodes or not work_nodes or not completion_nodes:
        errors.append("背景→目的→やったこと→根拠をつなぐ参照情報が不足している")

    for identifier in problem_nodes:
        if report.id_section.get(identifier) != "background" or not normalize("".join(report.id_text.get(identifier, []))):
            errors.append("具体的な困りごとの参照要素は背景区分内に置く")
        attrs = report.id_attrs.get(identifier, {})
        origin_source = (attrs.get("data-origin-source") or "").strip()
        origin_issue_number = (attrs.get("data-origin-issue-number") or "").strip()
        source_links = report.id_links.get(identifier, [])
        expected_source = (expected_origin_sources or {}).get(origin_issue_number)
        if not origin_issue_number or origin_issue_number not in {
            str(item.get("issue_number")) for item in report.issue_title_records
        }:
            errors.append("背景の起点を、h1にある対象Issue番号へ結びつける")
        if not expected_source or origin_source != expected_source or origin_source not in source_links:
            errors.append("背景の困りごとに起点の一次資料リンクを付ける")
        elif not re.fullmatch(
            r"https://github\.com/M0G3K0/image-to-3d-app/(?:issues|pull)/\d+(?:#issuecomment-\d+)?",
            origin_source,
        ):
            errors.append("背景の起点リンクは対象リポジトリのIssueかPRにする")

    purpose_to_problems: dict[str, list[str]] = {}
    rework_finding_ids = {
        identifier
        for identifier, attrs in report.id_attrs.items()
        if attrs.get("data-rework-finding") == "true"
        and report.id_section.get(identifier) == "supplemental-info"
    }
    for identifier, attrs in purpose_nodes.items():
        if report.id_section.get(identifier) != "purpose" or not normalize("".join(report.id_text.get(identifier, []))):
            errors.append("目的の参照要素は目的区分内に置く")
        refs = (attrs.get("data-problem-refs") or "").split()
        if not refs or any(ref not in problem_nodes for ref in refs):
            errors.append("各目的から背景の具体的な困りごとへの参照を正しく置く")
        purpose_to_problems[identifier] = refs
        rework_refs = (attrs.get("data-rework-finding-refs") or "").split()
        if any(ref not in rework_finding_ids for ref in rework_refs):
            errors.append("目的から今回の差し戻し指摘へ正しく参照する")
    covered_problems = {ref for refs in purpose_to_problems.values() for ref in refs}
    if set(problem_nodes) - covered_problems:
        errors.append("背景の具体的な困りごとが目的に結びついていない")

    work_to_purposes: dict[str, list[str]] = {}
    for identifier, item in work_nodes.items():
        if report.id_section.get(identifier) != "work-done":
            errors.append("目的を実施する項目はやったこと区分内に置く")
        refs = str(item.get("purpose_refs") or "").split()
        if not refs or any(ref not in purpose_nodes for ref in refs):
            errors.append("やったことの各項目から目的への参照を正しく置く")
        work_to_purposes[identifier] = refs
        links = item.get("links", [])
        assert isinstance(links, list)
        for link in links:
            assert isinstance(link, dict)
            target = str(link.get("href", "")).removeprefix("#")
            card = cards_by_id.get(target)
            card_refs = card.get("work_refs", []) if card is not None else []
            if card is not None and identifier not in card_refs:
                errors.append("やったことのリンク先カードに、その作業の記録があることを示す")
    covered_purposes = {ref for refs in work_to_purposes.values() for ref in refs}
    if set(purpose_nodes) - covered_purposes:
        errors.append("目的がやったことの項目に結びついていない")

    evidence_to_work: dict[str, list[str]] = {}
    for identifier, item in completion_nodes.items():
        if report.id_section.get(identifier) != "completion-evidence":
            errors.append("完了の根拠の各項目を完了の根拠区分内に置く")
        classes = item.get("classes", [])
        if not isinstance(classes, list) or "completion-item" not in classes:
            errors.append("完了の根拠の各項目にcompletion-itemを付ける")
        refs = str(item.get("work_refs") or "").split()
        if not refs or any(ref not in work_nodes for ref in refs):
            errors.append("完了の根拠の各項目から、確かめた作業への参照を正しく置く")
        evidence_to_work[identifier] = refs
        links = item.get("links", [])
        assert isinstance(links, list)
        for link in links:
            assert isinstance(link, dict)
            target = str(link.get("href", "")).removeprefix("#")
            card = cards_by_id.get(target)
            card_refs = card.get("work_refs", []) if card is not None else []
            if card is not None and set(card_refs) != set(refs):
                errors.append("完了の根拠とリンク先カードに書かれた対象作業が一致する")
    covered_work = {ref for refs in evidence_to_work.values() for ref in refs}
    if set(work_nodes) - covered_work:
        errors.append("やったことの項目が完了の根拠に結びついていない")

    if len(work_nodes) != len(opening.work_items):
        errors.append("やったことの各項目に一意のidを付ける")
    if len(completion_nodes) != len(opening.completion_items):
        errors.append("完了の根拠の各項目に一意のidを付ける")

    errors.extend(validate_regression_traces(report, opening, evidence_cards))
    return errors


def validate_regression_traces(
    report: ReportParser,
    opening: OpeningAuditParser,
    evidence_cards: list[dict[str, object]],
) -> list[str]:
    """Trace findings through many-to-many work and verification groups."""
    errors: list[str] = []
    problem_by_key: dict[str, list[str]] = {}
    rework_by_key: dict[str, list[str]] = {}
    purpose_by_key: dict[str, list[str]] = {}
    work_by_key: dict[str, list[dict[str, object]]] = {}
    completion_by_key: dict[str, list[dict[str, object]]] = {}
    card_by_key: dict[str, list[dict[str, object]]] = {}

    for identifier, attrs in report.id_attrs.items():
        key = (attrs.get("data-regression-key") or "").strip()
        is_rework_finding = attrs.get("data-rework-finding") == "true"
        if is_rework_finding:
            if not key:
                errors.append("今回の改訂につながった指摘に一意の不備キーを付ける")
            if report.id_section.get(identifier) != "supplemental-info":
                errors.append("後の差し戻し指摘は背景ではなく補足情報に記録する")
            if not normalize("".join(report.id_text.get(identifier, []))) or not report.id_links.get(identifier):
                errors.append("後の差し戻し指摘に内容と一次資料リンクを付ける")
        if not key:
            continue
        if attrs.get("data-chain-problem") == "true":
            problem_by_key.setdefault(key, []).append(identifier)
        if is_rework_finding:
            rework_by_key.setdefault(key, []).append(identifier)
        if attrs.get("data-chain-purpose") == "true":
            purpose_by_key.setdefault(key, []).append(identifier)

    for item in opening.work_items:
        key = (report.id_attrs.get(str(item.get("id")), {}).get("data-regression-key") or "").strip()
        if key:
            work_by_key.setdefault(key, []).append(item)
    for item in opening.completion_items:
        key = (report.id_attrs.get(str(item.get("id")), {}).get("data-regression-key") or "").strip()
        if key:
            completion_by_key.setdefault(key, []).append(item)
    for card in evidence_cards:
        key = str(card.get("regression_key") or "").strip()
        if key:
            card_by_key.setdefault(key, []).append(card)

    duplicate_source_keys = set(problem_by_key) & set(rework_by_key)
    if duplicate_source_keys:
        errors.append("同じ不備を起点の問題と後の差し戻し指摘の両方に置かない")
    source_by_key = {**problem_by_key, **rework_by_key}
    keys = set(source_by_key)
    all_keys = set(source_by_key) | set(purpose_by_key) | set(work_by_key) | set(completion_by_key) | set(card_by_key)
    if not keys:
        if all_keys:
            errors.append("不備の出典から目的・作業・根拠・証跡まで同じキーで記録する")
        return errors

    for key in keys:
        if key in problem_by_key and key not in purpose_by_key:
            errors.append("起点の不備の目的は同じキーを持つ背景の一件だけを参照する")
        if key in rework_by_key and key not in purpose_by_key:
            errors.append("後の差し戻しに対応する目的は補足情報の指摘を参照する")

    for key, sources in source_by_key.items():
        if len(sources) != 1:
            errors.append("同じ不備キーの出典は一件にする")
    if any(key not in layer for key in keys for layer in [purpose_by_key, work_by_key, completion_by_key, card_by_key]) or all_keys != keys:
        errors.append("不備ごとに出典・目的・変更・検証結果・証跡カードを同じキーでつなぐ")

    id_to_key: dict[str, str] = {}
    for mapping in [problem_by_key, rework_by_key, purpose_by_key]:
        for key, identifiers in mapping.items():
            for identifier in identifiers:
                id_to_key[identifier] = key
    work_by_id: dict[str, dict[str, object]] = {}
    for key, items in work_by_key.items():
        for item in items:
            identifier = str(item.get("id"))
            id_to_key[identifier] = key
            work_by_id[identifier] = item
    for key, items in completion_by_key.items():
        for item in items:
            id_to_key[str(item.get("id"))] = key

    for key, identifiers in purpose_by_key.items():
        for identifier in identifiers:
            attrs = report.id_attrs.get(identifier, {})
            problem_refs = (attrs.get("data-problem-refs") or "").split()
            rework_refs = (attrs.get("data-rework-finding-refs") or "").split()
            matching = problem_refs if key in problem_by_key else rework_refs
            if not any(id_to_key.get(ref) == key for ref in matching):
                if key in problem_by_key:
                    errors.append("起点の不備の目的は同じキーを持つ背景の一件だけを参照する")
                else:
                    errors.append("後の差し戻しに対応する目的は補足情報の指摘を参照する")

    for key, items in work_by_key.items():
        for item in items:
            identifier = str(item.get("id"))
            refs = str(item.get("purpose_refs") or "").split()
            test_refs = (report.id_attrs.get(identifier, {}).get("data-test-refs") or "").split()
            if not any(id_to_key.get(ref) == key and ref in purpose_by_key.get(key, []) for ref in refs):
                errors.append("不備に対応する変更は同じキーを持つ目的を参照する")
            if not test_refs or any(not re.fullmatch(r"test_[a-z0-9_]+", ref) for ref in test_refs):
                errors.append("不備に対応する変更に自動テスト名を記す")

    for key, items in completion_by_key.items():
        for item in items:
            identifier = str(item.get("id"))
            refs = str(item.get("work_refs") or "").split()
            matching_refs = [ref for ref in refs if id_to_key.get(ref) == key and ref in work_by_id]
            attrs = report.id_attrs.get(identifier, {})
            test_refs = (attrs.get("data-test-refs") or "").split()
            expected_tests = sorted({
                test
                for ref in matching_refs
                for test in (report.id_attrs.get(ref, {}).get("data-test-refs") or "").split()
            })
            if not matching_refs:
                errors.append("不備の検証結果は同じキーを持つ一つ以上の変更を参照する")
            if sorted(test_refs) != expected_tests:
                errors.append("不備の検証結果に対応する変更と同じ自動テスト名を記す")

    for key, cards in card_by_key.items():
        for card in cards:
            refs = [str(ref) for ref in card.get("work_refs", [])]
            matching_refs = [ref for ref in refs if id_to_key.get(ref) == key and ref in work_by_id]
            tests = sorted(str(ref) for ref in card.get("test_refs", []))
            expected_tests = sorted({
                test
                for ref in matching_refs
                for test in (report.id_attrs.get(ref, {}).get("data-test-refs") or "").split()
            })
            if not matching_refs:
                errors.append("不備の証跡カードは同じキーを持つ一つ以上の変更を参照する")
            if tests != expected_tests:
                errors.append("不備の証跡カードに対応する変更と同じ自動テスト名を記す")
    return errors


def validate_structure(
    source: str,
    expected_issue_titles: dict[str, str] | None = None,
    expected_origin_sources: dict[str, str] | None = None,
) -> tuple[list[str], list[str]]:
    report = ReportParser()
    report.feed(source)
    opening = OpeningAuditParser()
    opening.feed(source)
    link_audit = LinkAuditParser()
    link_audit.feed(source)
    visual_audit = VisualAuditParser()
    visual_audit.feed(source)
    errors: list[str] = []
    warnings: list[str] = []
    errors.extend(opening.errors)

    kind = report.body_attrs.get("data-report-kind")
    action_needed = report.body_attrs.get("data-action-needed")
    if kind not in {"completion", "milestone", "decision"}:
        errors.append("bodyのdata-report-kindはcompletion・milestone・decisionのいずれか")
    if action_needed not in {"true", "false"}:
        errors.append("bodyのdata-action-neededはtrueまたはfalse")
    if kind == "completion" and visual_audit.visual_change not in {"true", "false"}:
        errors.append("bodyのdata-visual-changeはtrueまたはfalse")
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

    if link_audit.unlinked_numbers:
        errors.append("Issue番号・PR番号は種類を示す短い言葉とリンクを付ける: " + ", ".join(link_audit.unlinked_numbers))
    for anchor in link_audit.anchors:
        anchor_text = str(anchor.get("text", ""))
        classes = anchor.get("classes", [])
        assert isinstance(classes, list)
        if len(anchor_text) > MAX_SHORT_LINK_CHARS and "issue-title" not in classes:
            errors.append(f"長い文章をリンクにせず、本文の末尾に短いリンクを置く（{MAX_SHORT_LINK_CHARS}字以内）")
        if "issue-title" in classes:
            continue
        for number in re.findall(r"#(\d+)", anchor_text):
            if re.search(rf"Issue\s+#{re.escape(number)}(?!\d)", anchor_text):
                if issue_number_from_github_url(str(anchor.get("href", ""))) != number:
                    errors.append(f"Issue番号の表示とリンク先が一致しない: Issue #{number}")
            elif re.search(rf"PR\s+#{re.escape(number)}(?!\d)", anchor_text):
                if pull_number_from_github_url(str(anchor.get("href", ""))) != number:
                    errors.append(f"PR番号の表示とリンク先が一致しない: PR #{number}")
            else:
                errors.append("番号リンクにIssueまたはPRの種類を添える: " + anchor_text)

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
        titles_by_number: dict[str, str] = {}
        for title in report.issue_title_records:
            href = str(title["href"])
            issue_number = issue_number_from_github_url(href)
            if not title["in_h1"] or not normalize(str(title["text"])) or not issue_number:
                errors.append("各Issueの正式タイトルとリンクをh1の中に置く")
            else:
                title_numbers.append(issue_number)
                titles_by_number[issue_number] = normalize(str(title["text"]))
        if expected_issue_titles is None:
            errors.append("一次資料の正式タイトルを --official-title ISSUE番号=正式タイトル で渡す")
        else:
            if set(expected_issue_titles) != set(title_numbers):
                errors.append("h1のIssue番号と一次資料から渡した正式タイトルの対象が一致しない")
            for issue_number, expected_title in expected_issue_titles.items():
                actual_title = titles_by_number.get(issue_number)
                if actual_title is not None and actual_title != normalize(expected_title):
                    errors.append(f"Issue #{issue_number}のh1が一次資料の正式タイトルと一致しない")
        if expected_origin_sources is None:
            errors.append("一次資料の起点URLを --origin-source ISSUE番号=URL で渡す")
        elif set(expected_origin_sources) != set(title_numbers):
            errors.append("h1のIssue番号と一次資料から渡した起点URLの対象が一致しない")
        else:
            for issue_number, origin_url in expected_origin_sources.items():
                parsed_origin = urlsplit(origin_url)
                if (
                    parsed_origin.hostname != CANONICAL_GITHUB_HOST
                    or not re.fullmatch(
                        r"/M0G3K0/image-to-3d-app/(?:issues|pull)/\d+",
                        parsed_origin.path,
                    )
                ):
                    errors.append(f"Issue #{issue_number}の起点URLが正しいGitHub記録ではない")
        number_links = [
            anchor for anchor in link_audit.anchors
            if "issue-number" in anchor.get("classes", [])
        ]
        number_targets = [
            issue_number_from_github_url(str(anchor.get("href", "")))
            for anchor in number_links
        ]
        if not title_numbers or len(title_numbers) != len(set(title_numbers)) or set(title_numbers) != set(number_targets):
            errors.append("正式タイトルと末尾に添えたIssue番号リンクが一致しない")
        if any(not anchor.get("in_h1") for anchor in number_links):
            errors.append("Issue番号は正式タイトルの末尾にあるh1内でリンクする")
        expected_h1_classes = [item for _ in title_numbers for item in (["issue-title"], ["issue-number"])]
        actual_h1_classes = [classes for classes, _ in report.h1_anchor_sequence]
        if actual_h1_classes != expected_h1_classes:
            errors.append("h1は正式タイトルを先に置き、Issue番号を末尾に添える")

        background = normalize("".join(report.section_text.get("background", [])))
        if len(re.findall(r"[。！？]", background)) != 2:
            errors.append("背景は人が大切にすることと今回の困りごとを2文で書く")
        purpose = normalize("".join(report.section_text.get("purpose", [])))
        if not purpose or "{{" in purpose:
            errors.append("目的区分に目的と発端がない")
        if opening.paragraph_counts.get("purpose", 0) != 1:
            errors.append("目的は発端への言及を含む1つの簡潔な段落にする")
        purpose_sentences = len(re.findall(r"[。！？]", purpose))
        if not 1 <= purpose_sentences <= 2:
            errors.append("目的は1〜2文に収める")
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
            errors.append("補足情報にPRのマージ状態を明記する")
        else:
            pr_text = normalize("".join(report.id_text.get("pull-request-status", [])))
            if report.id_section.get("pull-request-status") != "supplemental-info":
                errors.append("PR一覧と状態は補足情報に置く")
            if not pr_text or not re.search(r"未マージ|マージ済み|PRなし", pr_text):
                errors.append("PRの状態を未マージ・マージ済み・PRなしのいずれかで示す")
        if "out-of-scope" not in ids or not normalize("".join(report.id_text.get("out-of-scope", []))):
            errors.append("補足情報に今回の対象外を具体的に書く")
        elif report.id_section.get("out-of-scope") != "supplemental-info":
            errors.append("対象外の説明は補足情報に置く")

        expected_flow = [
            ("section", section_id) for section_id, _ in OPENING_SECTIONS
        ] + [
            ("opening-note", "opening-note"),
            ("section", "evidence-details"),
            ("section", "supplemental-info"),
        ]
        if opening.top_level_flow != expected_flow:
            errors.append("冒頭4区分の後に1行注記を置き、証跡と補足情報を続ける")
        if opening.note_count != 1 or not opening.note_outside_section:
            errors.append("冒頭4区分の直後に補足情報へ進む1行注記を置く")
        elif "#supplemental-info" not in report.id_links.get("opening-note", []):
            errors.append("冒頭の1行注記から補足情報へ移れるようにする")
        note_text = normalize("".join(report.id_text.get("opening-note", [])))
        if "未マージ" not in note_text and "PRなし" not in note_text:
            errors.append("冒頭注記に未マージPRの番号と状態、またはPRなしを直接書く")
        if "対象外:" not in note_text:
            errors.append("冒頭注記に主な対象外項目を直接書く")
        if "未実施:" not in note_text:
            errors.append("冒頭注記に未実施項目または「なし」を直接書く")
        if re.search(r"(?:対象外|未実施):\s*(?:詳しくは)?補足情報(?:に記載|を参照|参照)", note_text):
            errors.append("冒頭注記の対象外・未実施は項目を直接書き、補足情報への誘導だけにしない")
        unmerged_pr_links = [
            href for href in report.id_links.get("opening-note", [])
            if pull_number_from_github_url(href)
        ]
        if "未マージ" in note_text and not unmerged_pr_links:
            errors.append("冒頭注記の未マージPR番号をPRへのリンクにする")
        opening_chars = len(normalize("".join(opening.opening_text)))
        if opening_chars > MAX_OPENING_CHARS:
            errors.append(f"冒頭4区分と注記は{MAX_OPENING_CHARS}字以内にする（現在{opening_chars}字）")
        if len(opening.work_items) > MAX_OPENING_ITEMS:
            errors.append(f"やったことは{MAX_OPENING_ITEMS}項目以内にする")
        if len(opening.completion_items) > MAX_OPENING_ITEMS:
            errors.append(f"完了の根拠は{MAX_OPENING_ITEMS}項目以内にする")
        if opening.section_tags.get("work-done", Counter()).get("ul", 0) != 1:
            errors.append("やったことは1つの一覧にまとめる")
        if opening.section_tags.get("completion-evidence", Counter()).get("ul", 0) != 1:
            errors.append("完了の根拠は1つの一覧にまとめる")
        if opening.section_tags.get("work-done", Counter()).get("li", 0) != len(opening.work_items):
            errors.append("やったことの各項目を単純な一覧にする")
        if opening.section_tags.get("completion-evidence", Counter()).get("li", 0) != len(opening.completion_items):
            errors.append("完了の根拠の各項目を単純な一覧にする")
        if opening.paragraph_counts.get("background", 0) != 1:
            errors.append("背景は一つの2文段落にする")

        opening_prose = " ".join(
            normalize("".join(report.section_text.get(section_id, [])))
            for section_id, _ in OPENING_SECTIONS
        )
        if OPENING_IMPLEMENTATION_TERMS.search(opening_prose):
            errors.append("冒頭4区分にHTMLの属性名や内部実装の説明を書かない")

        work_items = [normalize("".join(parts)) for parts in report.work_item_text]
        if not work_items:
            errors.append("やったことの項目がない")
        for item in work_items:
            if item.count("。") != 1 or not (20 <= len(item) <= 100):
                errors.append("やったことは変更ごとに20〜100字の1文で書く")
                break
        card_parser = EvidenceCardParser()
        card_parser.feed(source)
        card_heading_ids = [str(card["heading_id"]) for card in card_parser.cards]
        card_id_set = set(card_heading_ids)
        errors.extend(validate_causal_chain(report, opening, card_parser.cards, expected_origin_sources))
        for index_item in opening.work_items:
            errors.extend(validate_evidence_index_item(index_item, card_id_set, "やったことの各項目"))
        for index_item in opening.completion_items:
            errors.extend(validate_evidence_index_item(index_item, card_id_set, "完了の根拠の各項目"))
            completion_text = normalize(str(index_item.get("text", "")))
            if COMPLETION_ACTION_WORDS.search(completion_text):
                errors.append("完了の根拠には変更作業でなく、確かめた事実を書く")
            proof_kind = str(index_item.get("proof_kind") or "")
            if proof_kind not in VALID_PROOF_KINDS:
                errors.append("完了の根拠に検証の種類を記録する")

        for index_item in opening.completion_items:
            links = index_item.get("links", [])
            if not isinstance(links, list) or len(links) != 1:
                continue
            link = links[0]
            if not isinstance(link, dict):
                continue
            card = next(
                (card for card in card_parser.cards if card.get("heading_id") == str(link.get("href", "")).removeprefix("#")),
                None,
            )
            if card is not None and str(card.get("proof_kind") or "") != str(index_item.get("proof_kind") or ""):
                errors.append("完了の根拠と証跡カードの検証種類が一致しない")

        if visual_audit.visual_change == "true":
            valid_comparisons = []
            for figure in visual_audit.figures:
                images = figure.get("images", [])
                caption = normalize("".join(figure.get("caption", [])))
                if (
                    isinstance(images, list)
                    and images
                    and all(re.match(r"^data:image/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+$", str(image.get("src", ""))) for image in images)
                    and all(normalize(str(image.get("alt", ""))) for image in images)
                    and "変更前" in caption and "変更後" in caption
                ):
                    valid_comparisons.append(figure)
            if not valid_comparisons:
                errors.append("表示を変えた報告には、変更前後の画像をHTMLへ埋め込んだ比較を置く")

        if "requirement-coverage" not in ids or not report.requirement_rows:
            errors.append("補足情報に対象Issueの要件と扱いを一件ずつ記録する")
        elif report.id_section.get("requirement-coverage") != "supplemental-info":
            errors.append("対象Issueの要件一覧は補足情報に置く")
        requirement_numbers: list[str] = []
        work_item_ids = {str(item.get("id")) for item in opening.work_items if item.get("id")}
        requirement_ids: list[str] = []
        covered_requirement_work: set[str] = set()
        for row in report.requirement_rows:
            issue_number = row.get("issue_number")
            disposition = row.get("disposition")
            row_text = normalize(str(row.get("text", "")))
            requirement_id = str(row.get("id") or "")
            requirement_ids.append(requirement_id)
            row_links = row.get("links", [])
            row_work_refs = row.get("work_refs", [])
            if row.get("section_id") != "supplemental-info":
                errors.append("対象Issueの要件と扱いを補足情報に置く")
            if not issue_number or disposition not in VALID_REQUIREMENT_DISPOSITIONS or len(row_text) < 30:
                errors.append("要件ごとにIssue番号・扱い・理由を明記する")
            elif not re.search(rf"#{re.escape(str(issue_number))}(?!\d)", row_text):
                errors.append("要件の行に対応するIssue番号がない")
            else:
                requirement_numbers.append(str(issue_number))
            if not requirement_id or not row_work_refs or any(ref not in work_item_ids for ref in row_work_refs):
                errors.append("Issue全体の要件ごとに対応する変更項目IDを記録する")
            else:
                covered_requirement_work.update(str(ref) for ref in row_work_refs)
            if not isinstance(row_links, list) or not row_links or any(not is_primary_source_url(str(href)) for href in row_links):
                errors.append("Issue全体の各要件に一次資料の絶対URLを付ける")
            elif any(issue_number_from_primary_source_url(str(href)) != str(issue_number) for href in row_links):
                errors.append("要件の一次資料リンクは同じIssue本文またはそのコメントへ向ける")
        if len(requirement_ids) != len(set(requirement_ids)):
            errors.append("Issue要件の行に一意のIDを付ける")
        if work_item_ids - covered_requirement_work:
            errors.append("やったことの各変更領域をIssue要件一覧からたどれるようにする")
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
        if has_action and not normalize("".join(report.action_text)):
            errors.append("POに頼む行動が空欄")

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
        if report.evidence_index_links != card_heading_ids:
            errors.append("完了の根拠と証跡カードが1対1で対応していない")
        work_card_order = [
            str(item["links"][0].get("href", ""))
            for item in opening.work_items
            if isinstance(item.get("links"), list) and len(item["links"]) == 1 and isinstance(item["links"][0], dict)
        ]
        proof_card_order = [
            str(item["links"][0].get("href", ""))
            for item in opening.completion_items
            if isinstance(item.get("links"), list) and len(item["links"]) == 1 and isinstance(item["links"][0], dict)
        ]
        if len(work_card_order) > 1 and work_card_order == proof_card_order:
            errors.append("変更領域と検証種類を同じ順番・件数の証跡一覧にしない")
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
    parser.add_argument(
        "--official-title",
        action="append",
        default=[],
        metavar="ISSUE_NUMBER=TITLE",
        help="一次資料から確認した正式タイトル。対象Issueごとに指定する",
    )
    parser.add_argument(
        "--origin-source",
        action="append",
        default=[],
        metavar="ISSUE_NUMBER=URL",
        help="Issue本文または最初の起点記録で確認したURL。対象Issueごとに指定する",
    )
    args = parser.parse_args()
    try:
        source = args.html_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"検査対象を読めない: {error}", file=sys.stderr)
        return 2

    expected_issue_titles: dict[str, str] = {}
    for value in args.official_title:
        issue_number, separator, title = value.partition("=")
        if not separator or not issue_number.isdigit() or not normalize(title):
            print("正式タイトルは ISSUE_NUMBER=TITLE の形で指定する", file=sys.stderr)
            return 2
        if issue_number in expected_issue_titles:
            print(f"Issue #{issue_number}の正式タイトルが重複している", file=sys.stderr)
            return 2
        expected_issue_titles[issue_number] = title

    expected_origin_sources: dict[str, str] = {}
    for value in args.origin_source:
        issue_number, separator, url = value.partition("=")
        if not separator or not issue_number.isdigit() or not normalize(url):
            print("起点URLは ISSUE_NUMBER=URL の形で指定する", file=sys.stderr)
            return 2
        if issue_number in expected_origin_sources:
            print(f"Issue #{issue_number}の起点URLが重複している", file=sys.stderr)
            return 2
        expected_origin_sources[issue_number] = url

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    print(f"検査対象のSHA-256: {digest}")
    errors, warnings = validate_structure(
        source,
        expected_issue_titles=expected_issue_titles or None,
        expected_origin_sources=expected_origin_sources or None,
    )
    if errors:
        print("構造検査に失敗:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        for warning in warnings:
            print(f"警告: {warning}", file=sys.stderr)
        return 1
    print(
        f"理想形の冒頭4区分（{MAX_OPENING_CHARS}字以内）、一次資料との正式タイトル一致、短いリンクと番号、要件の扱い、URL、証跡3行（各行{MAX_EVIDENCE_ROW_CHARS}字以内）を確認: {args.html_file}"
    )
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
