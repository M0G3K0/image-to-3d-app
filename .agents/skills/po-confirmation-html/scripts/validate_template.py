#!/usr/bin/env python3
"""Check the structure and form of a PO-facing HTML report."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections import Counter
from dataclasses import dataclass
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
VALID_PROOF_KINDS = {
    "cause-analysis", "tests-ci", "regeneration-structure", "first-look",
    "visual-comparison", "visual-screen", "other",
}
VALID_PO_FEEDBACK_DECISIONS = {"pending", "accepted_by_po", "rejected_by_po"}
BANNED_WORDS = re.compile(r"など|(?<![一-龯々])等(?![一-龯々])|所定の|N個|言い戻し検定|接続モック|文書CI|回帰テスト|地図")
BANNED_REFERENCES = re.compile(r"上記|前述|上述|前項|前者|後者|先ほど|前の(?:節|項|欄)")
BANNED_STYLE = re.compile(
    r"(?:です|でした|ます|ました|ません|ましょう|ください|ございます)(?=[。！？\s]|$)|"
    r"(?:(?:たんだ|るんだ|なんだ|のだ)|(?<![たまいん])だ)"
    r"(?=[。！？\s:]|$|が|けど|けれど|と思う|と考える|といえる|と言える)"
)
AI_DONE_CLAIMS = re.compile(r"Codex.{0,12}(?:Doneにできる|Doneにしてよい|完了にできる|完了にしてよい)")
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
INLINE_TAGS = {"a", "b", "em", "i", "span", "strong"}


def normalize(value: str) -> str:
    return " ".join(value.split())


@dataclass(frozen=True)
class HistoryEvent:
    date: str
    source_urls: tuple[str, ...]


def _table_cells(line: str) -> list[str] | None:
    stripped = line.strip()
    if not stripped.startswith("|") or not stripped.endswith("|"):
        return None
    return [cell.strip() for cell in stripped[1:-1].split("|")]


def extract_history_timeline(history: str) -> tuple[list[HistoryEvent], list[str]]:
    """Read every dated row from history tables with date/event/source columns."""
    lines = history.splitlines()
    events: list[HistoryEvent] = []
    errors: list[str] = []
    index = 0
    while index + 1 < len(lines):
        headers = _table_cells(lines[index])
        separators = _table_cells(lines[index + 1])
        if (
            headers
            and separators
            and len(headers) >= 3
            and len(separators) == len(headers)
            and "日時" in headers[0]
            and "一次資料" in headers[-1]
        ):
            index += 2
            while index < len(lines):
                cells = _table_cells(lines[index])
                if not cells:
                    break
                if len(cells) != len(headers):
                    errors.append("経緯記録の日時・出来事・一次資料表で列数が一致しない")
                    index += 1
                    continue
                date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", cells[0])
                if date_match:
                    date = date_match.group(1)
                    urls = tuple(re.findall(r"\[[^\]]+\]\((https?://[^)]+)\)", cells[-1]))
                    if not urls:
                        errors.append(f"経緯記録の{date}の行に一次資料URLがない")
                    elif any(not is_primary_source_url(url) for url in urls):
                        errors.append(f"経緯記録の{date}の行に直接開ける一次資料URLでないものがある")
                    else:
                        events.append(HistoryEvent(date, urls))
                index += 1
            continue
        index += 1
    if not events:
        errors.append("経緯記録に日時・出来事・一次資料の表から読める日付つき行がない")
    return sorted(events, key=lambda event: event.date), errors


class TimelineParser(HTMLParser):
    """Collect the ordered list under the supplemental timeline heading."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_supplement = False
        self.supplement_depth = 0
        self.heading_parts: list[str] | None = None
        self.timeline_heading_seen = False
        self.timeline_active = False
        self.ol_depth = 0
        self.li_depth = 0
        self.current: dict[str, object] | None = None
        self.rows: list[dict[str, object]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "section" and attributes.get("id") == "supplemental-info":
            self.in_supplement = True
            self.supplement_depth = 1
        elif tag == "section" and self.in_supplement:
            self.supplement_depth += 1
        if not self.in_supplement:
            return
        if tag == "h3":
            self.heading_parts = []
        elif tag == "ol" and self.timeline_heading_seen and not self.timeline_active:
            self.timeline_active = True
            self.timeline_heading_seen = False
            self.ol_depth = 1
        elif self.timeline_active and tag == "ol":
            self.ol_depth += 1
        elif self.timeline_active and tag == "li":
            self.li_depth += 1
            if self.ol_depth == 1 and self.li_depth == 1:
                self.current = {"date": None, "urls": []}
        elif self.timeline_active and tag == "time" and self.current is not None:
            self.current["date"] = attributes.get("datetime")
        elif self.timeline_active and tag == "a" and self.current is not None and self.ol_depth == 1:
            self.current["urls"].append(attributes.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "h3" and self.heading_parts is not None:
            self.timeline_heading_seen = normalize("".join(self.heading_parts)) == "実際に起きたこと"
            self.heading_parts = None
        elif self.timeline_active and tag == "li":
            if self.li_depth == 1 and self.ol_depth == 1 and self.current is not None:
                self.rows.append(self.current)
                self.current = None
            self.li_depth = max(0, self.li_depth - 1)
        elif self.timeline_active and tag == "ol":
            self.ol_depth = max(0, self.ol_depth - 1)
            if self.ol_depth == 0:
                self.timeline_active = False
        elif tag == "section" and self.in_supplement:
            self.supplement_depth = max(0, self.supplement_depth - 1)
            if self.supplement_depth == 0:
                self.in_supplement = False

    def handle_data(self, data: str) -> None:
        if self.heading_parts is not None:
            self.heading_parts.append(data)


class OpeningNoteClaimParser(HTMLParser):
    """Extract the out-of-scope and unperformed claims without comparing IDs alone."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_note = False
        self.category: str | None = None
        self.claims: dict[str, list[str]] = {"対象外": [], "未実施": []}
        self.links: dict[str, list[str]] = {"対象外": [], "未実施": []}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if attributes.get("id") == "opening-note":
            self.in_note = True
        elif self.in_note and tag == "a" and self.category:
            self.links[self.category].append(attributes.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self.in_note:
            self.in_note = False
            self.category = None

    def handle_data(self, data: str) -> None:
        if not self.in_note:
            return
        cursor = 0
        for match in re.finditer(r"(対象外|未実施):", data):
            if self.category:
                self.claims[self.category].append(data[cursor:match.start()])
            self.category = match.group(1)
            cursor = match.end()
        if self.category:
            self.claims[self.category].append(data[cursor:])

    def has_duplicate_claim(self) -> bool:
        def key(category: str) -> tuple[str, tuple[str, ...]]:
            text = "".join(self.claims[category])
            text = re.sub(r"[\s:：。．、,;；・／/]+", "", text)
            hrefs = tuple(self.links[category])
            return text, hrefs

        out_scope = key("対象外")
        unperformed = key("未実施")
        return bool(out_scope[0] and out_scope[1] and out_scope == unperformed)


def issue_number_from_github_url(href: str) -> str | None:
    parsed = urlsplit(href)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.hostname != CANONICAL_GITHUB_HOST or len(parts) < 4:
        return None
    if parts[:3] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY, "issues"]:
        return None
    return parts[3] if parts[3].isdigit() else None


def pull_number_from_github_url(href: str) -> str | None:
    parsed = urlsplit(href)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.hostname != CANONICAL_GITHUB_HOST or len(parts) < 4:
        return None
    if parts[:3] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY, "pull"]:
        return None
    return parts[3] if parts[3].isdigit() else None


def is_primary_source_url(href: str) -> bool:
    """Accept direct absolute links to primary GitHub records in this repository."""
    parsed = urlsplit(href)
    if parsed.scheme != "https" or parsed.hostname != CANONICAL_GITHUB_HOST or parsed.query:
        return False
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parts[:2] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY]:
        return False
    if len(parts) == 4 and parts[2] in {"issues", "pull"} and parts[3].isdigit():
        return not parsed.fragment or bool(re.fullmatch(r"issuecomment-\d+", parsed.fragment))
    if len(parts) == 4 and parts[2] == "commit" and not parsed.fragment:
        return bool(re.fullmatch(r"[0-9a-fA-F]{7,40}", parts[3]))
    if len(parts) == 5 and parts[2:4] == ["actions", "runs"] and not parsed.fragment:
        return parts[4].isdigit()
    if len(parts) == 5 and parts[2] == "pull" and parts[3].isdigit() and parts[4] == "checks" and not parsed.fragment:
        return True
    if (
        len(parts) == 6
        and parts[2] == "pull"
        and parts[3].isdigit()
        and parts[4] == "commits"
        and re.fullmatch(r"[0-9a-fA-F]{7,40}", parts[5])
        and not parsed.fragment
    ):
        return True
    if (
        len(parts) >= 5
        and parts[2] == "blob"
        and re.fullmatch(r"[0-9a-fA-F]{40}", parts[3])
        and (not parsed.fragment or re.fullmatch(r"L\d+(?:-L\d+)?", parsed.fragment))
    ):
        return True
    return False


class ReportParser(HTMLParser):
    """Collect visible structure and form without interpreting prose meaning."""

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
        self.section_stack: list[str | None] = []
        self.section_text: dict[str, list[str]] = {}
        self.section_tags: dict[str, Counter[str]] = {}
        self.paragraph_counts: Counter[str] = Counter()
        self.top_level_flow: list[tuple[str, str | None]] = []
        self.current_heading: list[str] | None = None
        self.current_heading_section: str | None = None
        self.h1_parts: list[str] = []
        self.h1_count = 0
        self.h1_active = False
        self.h1_flow: list[str] = []
        self.formal_titles: list[str] = []
        self.formal_title_parts: list[str] | None = None
        self.opening_seen_after_title = False
        self.opening_text: list[str] = []
        self.opening_note_text: list[str] = []
        self.opening_note_links: list[str] = []
        self.opening_note_count = 0
        self.opening_note_active = False
        self.forbidden_elements: list[str] = []
        self.all_anchors: list[dict[str, object]] = []
        self.current_anchor: dict[str, object] | None = None
        self.unlinked_numbers: list[str] = []
        self.skip_text_depth = 0
        self.element_stack: list[dict[str, str | None]] = []
        self.current_item: dict[str, object] | None = None
        self.current_item_kind: str | None = None
        self.current_feedback: dict[str, object] | None = None
        self.work_items: list[dict[str, object]] = []
        self.completion_items: list[dict[str, object]] = []
        self.feedback_rows: list[dict[str, object]] = []
        self.visible_text: list[str] = []

    @property
    def current_section_id(self) -> str | None:
        return self.section_stack[0] if self.section_stack else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        identifier = attributes.get("id")
        classes = (attributes.get("class") or "").split()

        if tag == "body":
            self.body_attrs = attributes
        if self.h1_active and tag not in {"h1", "span", "a"}:
            self.h1_flow.append("other-element")
        if identifier:
            self.ids.append(identifier)
            self.id_attrs[identifier] = attributes
            self.id_text[identifier] = []
            self.id_links[identifier] = []
        if tag == "section":
            if not self.section_stack:
                self.opening_seen_after_title = self.h1_count > 0
                self.top_level_flow.append(("section", identifier))
            self.section_stack.append(identifier)
        if identifier:
            self.id_section[identifier] = self.current_section_id

        section_id = self.current_section_id
        if section_id in {item[0] for item in OPENING_SECTIONS}:
            self.section_tags.setdefault(section_id, Counter())[tag] += 1
            root_section = tag == "section" and identifier == section_id and len(self.section_stack) == 1
            if not root_section:
                allowed = set(INLINE_TAGS) | {"h2", "p", "ul", "li"}
                if tag not in allowed:
                    self.forbidden_elements.append(f"冒頭区分内の{tag}")
                if len(self.section_stack) > 1:
                    self.forbidden_elements.append("冒頭区分内の入れ子区分")
            if section_id in {"background", "purpose"} and tag not in ({"section", "h2", "p"} | INLINE_TAGS):
                self.forbidden_elements.append(f"背景・目的区分内の{tag}")
            if tag == "p":
                self.paragraph_counts[section_id] += 1
                if section_id == "completion-evidence" and identifier == "actions":
                    pass
                elif section_id not in {"background", "purpose"}:
                    self.forbidden_elements.append("冒頭の一覧以外の段落")
            if tag == "ul" and section_id not in {"work-done", "completion-evidence"}:
                self.forbidden_elements.append("背景・目的の一覧")
            if tag == "li" and section_id not in {"work-done", "completion-evidence"}:
                self.forbidden_elements.append("背景・目的の箇条書き")

        if tag == "h1":
            self.h1_count += 1
            self.h1_parts = []
            self.h1_flow = []
            self.formal_titles = []
            self.h1_active = True
        elif tag == "h2":
            self.current_heading = []
            self.current_heading_section = self.section_stack[-1] if self.section_stack else None
        elif tag == "span" and "formal-title" in classes and self.h1_active:
            self.formal_title_parts = []
            self.h1_flow.append("formal-title")
        elif tag == "span" and self.h1_active:
            self.h1_flow.append("other-element")
        elif tag == "a":
            href = attributes.get("href") or ""
            anchor = {
                "href": href,
                "classes": classes,
                "text_parts": [],
                "text": "",
                "in_h1": self.h1_active,
            }
            self.current_anchor = anchor
            self.all_anchors.append(anchor)
            self.all_links.append(href)
            if self.h1_active:
                self.h1_flow.append("issue-number" if "issue-number" in classes else "other-link")
            if href.startswith("#"):
                self.internal_links.append(href[1:])
            for node in self.element_stack:
                node_id = node.get("id")
                if node_id:
                    self.id_links[node_id].append(href)
            if self.opening_note_active:
                self.opening_note_links.append(href)
            if self.current_item is not None:
                self.current_item["links"].append(anchor)
                self.current_item["link_started"] = True
            if self.current_feedback is not None:
                self.current_feedback["links"].append(anchor)
        elif tag == "img":
            self.image_alts.append(attributes.get("alt"))
        elif tag in {"table", "details", "summary"}:
            self.forbidden_elements.append(tag)

        if identifier == "opening-note":
            self.opening_note_count += 1
            self.opening_note_active = True
            if not self.section_stack:
                self.top_level_flow.append(("opening-note", identifier))

        if tag == "li" and "work-item" in classes:
            self.current_item_kind = "work"
            self.current_item = {
                "text": [], "plain": [], "links": [], "after_link": False,
                "link_started": False, "section": section_id,
            }
        elif tag == "li" and "completion-item" in classes:
            self.current_item_kind = "completion"
            self.current_item = {
                "text": [], "plain": [], "links": [], "after_link": False,
                "link_started": False, "section": section_id,
                "proof_kind": attributes.get("data-proof-kind"),
            }
        if tag == "li" and "feedback-finding" in classes:
            self.current_feedback = {
                "decision": attributes.get("data-po-decision"), "text": [], "links": [],
            }

        if tag in {"style", "script"}:
            self.skip_text_depth += 1
        if tag not in VOID_TAGS:
            self.element_stack.append({"tag": tag, "id": identifier})

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1" and self.h1_active:
            self.h1_active = False
        if tag == "span" and self.formal_title_parts is not None:
            self.formal_titles.append(normalize("".join(self.formal_title_parts)))
            self.formal_title_parts = None
        if tag == "h2" and self.current_heading is not None:
            heading = normalize("".join(self.current_heading))
            if self.current_heading_section is not None:
                if len(self.section_stack) == 1:
                    self.sections.append((self.current_heading_section, heading))
            self.current_heading = None
            self.current_heading_section = None
        if tag == "a" and self.current_anchor is not None:
            self.current_anchor["text"] = normalize("".join(self.current_anchor["text_parts"]))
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
        if tag == "li" and self.current_feedback is not None:
            self.current_feedback["text"] = normalize("".join(self.current_feedback["text"]))
            self.feedback_rows.append(self.current_feedback)
            self.current_feedback = None
        if tag == "p" and self.opening_note_active:
            self.opening_note_active = False
        if tag in {"style", "script"} and self.skip_text_depth:
            self.skip_text_depth -= 1
        if tag == "section" and self.section_stack:
            self.section_stack.pop()
        for index in range(len(self.element_stack) - 1, -1, -1):
            if self.element_stack[index]["tag"] == tag:
                del self.element_stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self.skip_text_depth or not data.strip():
            return
        if not self.h1_active:
            self.visible_text.append(data)
        for node in self.element_stack:
            node_id = node.get("id")
            if node_id:
                self.id_text[node_id].append(data)
        if self.current_section_id:
            self.section_text.setdefault(self.current_section_id, []).append(data)
        if self.h1_active:
            self.h1_parts.append(data)
            self.opening_text.append(data)
        if self.formal_title_parts is not None:
            self.formal_title_parts.append(data)
        if self.current_section_id in {item[0] for item in OPENING_SECTIONS}:
            self.opening_text.append(data)
        if self.opening_note_active:
            self.opening_note_text.append(data)
            self.opening_text.append(data)
        if self.current_heading is not None:
            self.current_heading.append(data)
        if self.current_anchor is not None:
            self.current_anchor["text_parts"].append(data)
        else:
            self.unlinked_numbers.extend(re.findall(r"#\d+", data))
        if self.current_item is not None:
            self.current_item["text"].append(data)
            if self.current_anchor is None:
                self.current_item["plain"].append(data)
                if self.current_item["link_started"]:
                    self.current_item["after_link"] = True
        if self.current_feedback is not None:
            self.current_feedback["text"].append(data)


class EvidenceCardParser(HTMLParser):
    """Check evidence cards, their three labelled rows and record links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, object]] = []
        self.card: dict[str, object] | None = None
        self.capture: tuple[str, list[str]] | None = None
        self.current_label = ""
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "article" and "evidence-card" in classes:
            if self.card is not None:
                self.errors.append("証跡カードを入れ子にしない")
            self.card = {
                "heading_id": None, "heading": "", "proof_kind": None,
                "labels": [], "rows": [], "record_links": [], "table": False,
            }
        if self.card is None:
            return
        if tag == "h3":
            self.card["heading_id"] = attributes.get("id")
            self.card["proof_kind"] = attributes.get("data-proof-kind")
            self.capture = ("heading", [])
        elif tag == "dt":
            self.capture = ("label", [])
        elif tag == "dd":
            self.capture = ("row", [])
        elif tag == "table":
            self.card["table"] = True
        elif tag == "a" and self.current_label == "記録":
            self.card["record_links"].append(attributes.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if self.card is None:
            return
        capture_for = {"h3": "heading", "dt": "label", "dd": "row"}
        if tag in capture_for and self.capture and self.capture[0] == capture_for[tag]:
            kind, parts = self.capture
            value = normalize("".join(parts))
            if kind == "heading":
                self.card["heading"] = value
            elif kind == "label":
                self.current_label = value
                self.card["labels"].append(value)
            else:
                self.card["rows"].append((self.current_label, value))
            self.capture = None
        elif tag == "article":
            self._finish_card()

    def handle_data(self, data: str) -> None:
        if self.capture is not None:
            self.capture[1].append(data)

    def _finish_card(self) -> None:
        assert self.card is not None
        card = self.card
        labels = card["labels"]
        rows = card["rows"]
        if not card["heading_id"] or not card["heading"]:
            self.errors.append("証跡カードにidつきの見出しがない")
        if labels != ["やり方", "結果", "記録"] or len(rows) != 3:
            self.errors.append("証跡カードは「やり方・結果・記録」の3行にする")
        if card["proof_kind"] not in VALID_PROOF_KINDS:
            self.errors.append("証跡カードに検証の種類を記す")
        if not card["record_links"] or any(not is_primary_source_url(href) for href in card["record_links"]):
            self.errors.append("証跡カードの記録行は一次資料の直接リンクにする（相対パス不可）")
        if card["table"]:
            self.errors.append("証跡カードに表を入れない")
        if any(len(value) > MAX_EVIDENCE_ROW_CHARS for _, value in rows):
            self.errors.append(f"証跡カードの各行は{MAX_EVIDENCE_ROW_CHARS}字以内にする")
        self.cards.append(card)
        self.card = None
        self.current_label = ""


class VisualAuditParser(HTMLParser):
    """Check embedded comparison or real-screen evidence images."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.visual_change: str | None = None
        self.card_depth = 0
        self.figure: dict[str, object] | None = None
        self.figures: list[dict[str, object]] = []
        self.caption: list[str] | None = None
        self.current_proof_kind: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "body":
            self.visual_change = attributes.get("data-visual-change")
        elif tag == "article" and "evidence-card" in classes:
            self.card_depth += 1
            self.current_proof_kind = None
        elif tag == "h3" and self.card_depth:
            self.current_proof_kind = attributes.get("data-proof-kind")
        elif tag == "figure" and self.card_depth:
            figure_kind = None
            if attributes.get("data-visual-comparison") == "true":
                figure_kind = "comparison"
            elif attributes.get("data-visual-screen") == "true":
                figure_kind = "screen"
            if figure_kind:
                self.figure = {
                    "kind": figure_kind,
                    "proof_kind": self.current_proof_kind,
                    "images": [],
                    "caption": [],
                }
        elif tag == "img" and self.figure is not None:
            self.figure["images"].append({"src": attributes.get("src") or "", "alt": attributes.get("alt") or ""})
        elif tag == "figcaption" and self.figure is not None:
            self.caption = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "figcaption" and self.caption is not None and self.figure is not None:
            self.figure["caption"] = self.caption
            self.caption = None
        elif tag == "figure" and self.figure is not None:
            self.figures.append(self.figure)
            self.figure = None
        elif tag == "article" and self.card_depth:
            self.card_depth -= 1
            if self.card_depth == 0:
                self.current_proof_kind = None

    def handle_data(self, data: str) -> None:
        if self.caption is not None:
            self.caption.append(data)


class LinkAuditParser(HTMLParser):
    """Capture anchors and unlinked Issue/PR numbers in visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.in_h1 = False
        self.anchor: dict[str, object] | None = None
        self.anchors: list[dict[str, object]] = []
        self.unlinked_numbers: list[str] = []
        self.skip_text_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "body":
            self.in_body = True
        elif tag == "h1":
            self.in_h1 = True
        elif tag in {"style", "script"}:
            self.skip_text_depth += 1
        elif tag == "a":
            self.anchor = {
                "href": attributes.get("href") or "",
                "classes": (attributes.get("class") or "").split(),
                "text": [],
                "in_h1": self.in_h1,
            }

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.anchor is not None:
            self.anchor["text"] = normalize("".join(self.anchor["text"]))
            self.anchors.append(self.anchor)
            self.anchor = None
        elif tag == "h1":
            self.in_h1 = False
        elif tag == "body":
            self.in_body = False
        elif tag in {"style", "script"} and self.skip_text_depth:
            self.skip_text_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.in_body or self.skip_text_depth:
            return
        if self.anchor is not None:
            self.anchor["text"].append(data)
        else:
            self.unlinked_numbers.extend(re.findall(r"#\d+", data))


def validate_list_item(item: dict[str, object], card_ids: set[str], label: str) -> list[str]:
    errors: list[str] = []
    links = item.get("links", [])
    if not item.get("plain"):
        errors.append(f"{label}は説明を本文で書く")
    if len(links) != 1:
        errors.append(f"{label}は証跡カードへの短いリンクを1つ置く")
        return errors
    anchor = links[0]
    href = str(anchor.get("href", ""))
    text = str(anchor.get("text", ""))
    if href not in {f"#{identifier}" for identifier in card_ids}:
        errors.append(f"{label}のリンク先が証跡カードではない")
    if not re.fullmatch(r"\[?証跡\d+\]?", text):
        errors.append(f"{label}のリンク文字は「証跡」と番号だけにする")
    if item.get("after_link"):
        errors.append(f"{label}の証跡リンクを文末に置く")
    return errors


def validate_history_file(
    history_path: Path | None,
    issue_numbers: set[str] | None = None,
) -> list[str]:
    if history_path is None:
        return ["Issueの経緯記録を --issue-history FILE で指定する"]
    try:
        history = history_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [f"Issueの経緯記録を読めない: {history_path}"]
    frontmatter = re.match(r"\A---\s*\n(.*?)\n---\s*\n", history, re.S)
    if not frontmatter:
        return ["Issueの経緯記録に確認範囲を示すYAMLヘッダーがない"]
    metadata: dict[str, str] = {}
    for line in frontmatter.group(1).splitlines():
        match = re.match(r"^([a-z_]+):\s*(.*?)\s*$", line)
        if match:
            metadata[match.group(1)] = match.group(2).strip('"\'')
    if metadata.get("coverage_status") != "complete":
        return ["Issueの経緯記録はcoverage_status: completeにする"]
    checked_sources = set(item.strip() for item in metadata.get("checked_sources", "").split(","))
    required_sources = {"issue-body", "all-comments", "predecessor-issues", "related-prs"}
    if not required_sources.issubset(checked_sources):
        return ["経緯記録の確認範囲にIssue本文・全コメント・前身Issue・関連PRを含める"]
    if not metadata.get("coverage_start") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", metadata.get("coverage_end", "")):
        return ["経緯記録に確認した期間の開始点と終了日を記す"]
    recorded_issues = set(re.findall(r"\d+", metadata.get("issue", "") + "," + metadata.get("issues", "")))
    if issue_numbers and not issue_numbers.issubset(recorded_issues):
        return ["経緯記録の対象IssueがHTMLの対象と一致しない"]
    comment_count = metadata.get("issue_comment_count", "")
    latest_comment_id = metadata.get("latest_comment_id", "")
    checked_at = metadata.get("checked_at", "")
    if not comment_count.isdigit() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", checked_at):
        return ["経緯記録に確認済みコメント件数と確認日を記す"]
    if int(comment_count) and not latest_comment_id.isdigit():
        return ["経緯記録に最新コメントIDを記す"]
    if not int(comment_count) and latest_comment_id != "none":
        return ["コメントが0件の場合、最新コメントIDはnoneとする"]
    if issue_numbers:
        for number in issue_numbers:
            count_pair = re.search(rf"(?:^|,\s*){re.escape(number)}=(\d+)/(\d+)(?:,|$)", metadata.get("comment_counts", ""))
            if not count_pair or count_pair.group(1) != count_pair.group(2):
                return [f"経緯記録のIssue #{number}のコメント確認件数が一致しない"]
            if number == metadata.get("issue") and int(count_pair.group(1)) != int(comment_count):
                return ["経緯記録のコメント件数とIssue別の確認件数が一致しない"]
    if len(history.strip()) < 80:
        return ["Issueの経緯記録に必要な内容がない"]
    if not re.search(r"https://github\.com/M0G3K0/image-to-3d-app/(?:issues|pull|commit)/", history):
        return ["Issueの経緯記録に一次資料への直接リンクがない"]
    return []


def validate_history_timeline(source: str, history_path: Path | None) -> list[str]:
    if history_path is None:
        return []
    try:
        history = history_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []  # validate_history_file reports unreadable input.
    expected, errors = extract_history_timeline(history)
    if errors:
        return errors
    timeline = TimelineParser()
    timeline.feed(source)
    actual = timeline.rows
    if not actual:
        return ["補足情報の『実際に起きたこと』に順序付き時系列がない"]
    if len(actual) != len(expected):
        errors.append(f"経緯記録とHTML時系列の行数が一致しない（記録{len(expected)}行、HTML{len(actual)}行）")
    dates = [str(row.get("date") or "") for row in actual]
    if any(not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) for date in dates):
        errors.append("HTML時系列の各行に日付付きtime要素が必要")
    if dates != sorted(dates):
        errors.append("HTML時系列を日付の昇順に並べる")
    for number, (expected_event, actual_event) in enumerate(zip(expected, actual), start=1):
        if actual_event.get("date") != expected_event.date:
            errors.append(f"HTML時系列{number}行目の日付が経緯記録と一致しない")
        actual_urls = tuple(str(url) for url in actual_event.get("urls", []))
        if actual_urls != expected_event.source_urls:
            errors.append(f"HTML時系列{number}行目の一次資料URLが経緯記録と一致しない")
    return errors


def validate_structure(
    source: str,
    expected_issue_titles: dict[str, str] | None = None,
    history_path: Path | None = None,
    *,
    require_visual_change: bool = False,
) -> tuple[list[str], list[str]]:
    report = ReportParser()
    report.feed(source)
    links = LinkAuditParser()
    links.feed(source)
    evidence = EvidenceCardParser()
    evidence.feed(source)
    visual = VisualAuditParser()
    visual.feed(source)
    errors: list[str] = []
    warnings: list[str] = []
    requested_history_issues = set(expected_issue_titles or {})
    errors.extend(validate_history_file(history_path, requested_history_issues))
    errors.extend(validate_history_timeline(source, history_path))

    kind = report.body_attrs.get("data-report-kind")
    action_needed = report.body_attrs.get("data-action-needed")
    if kind not in {"completion", "milestone", "decision"}:
        errors.append("bodyのdata-report-kindはcompletion・milestone・decisionのいずれか")
    if action_needed not in {"true", "false"}:
        errors.append("bodyのdata-action-neededはtrueまたはfalse")
    if kind == "completion" and visual.visual_change not in {"true", "false"}:
        errors.append("bodyのdata-visual-changeはtrueまたはfalse")
    if require_visual_change and visual.visual_change != "true":
        errors.append("--require-visual-changeではbodyのdata-visual-changeをtrueにする")
    if "viewport" not in source.lower() or "width=device-width" not in source.lower():
        errors.append("viewport metaがない")

    ids = set(report.ids)
    duplicates = [identifier for identifier, count in Counter(report.ids).items() if count > 1]
    if duplicates:
        errors.append("idが重複している: " + ", ".join(sorted(duplicates)))
    if any(target not in ids for target in report.internal_links):
        errors.append("内部リンクの参照先がない")
    if any(alt is None or not normalize(alt) for alt in report.image_alts):
        errors.append("altがない、または空の画像がある")
    if report.forbidden_elements:
        errors.append("表・隠し要素・冒頭の別ブロックを使わない: " + ", ".join(sorted(set(report.forbidden_elements))))

    for href in report.all_links:
        parsed = urlsplit(href)
        if parsed.hostname == CANONICAL_GITHUB_HOST:
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            if parts[:2] != [CANONICAL_GITHUB_OWNER, CANONICAL_REPOSITORY]:
                errors.append(f"GitHub URLの所有者またはリポジトリが違う: {href}")

    if links.unlinked_numbers:
        errors.append("Issue・PR番号に種類表示とリンクを付ける: " + ", ".join(links.unlinked_numbers))
    for anchor in links.anchors:
        text = str(anchor.get("text", ""))
        classes = anchor.get("classes", [])
        if not isinstance(classes, list):
            classes = []
        if len(text) > MAX_SHORT_LINK_CHARS:
            errors.append(f"通常リンクは{MAX_SHORT_LINK_CHARS}字以内にする")
        for number in re.findall(r"#(\d+)", text):
            issue_number = re.search(rf"Issue\s+#{re.escape(number)}(?!\d)", text)
            pr_number = re.search(rf"PR\s+#{re.escape(number)}(?!\d)", text)
            href = str(anchor.get("href", ""))
            title_number = "issue-number" in classes and anchor.get("in_h1") is True
            if title_number:
                if text != f"#{number}" or issue_number_from_github_url(href) != number:
                    errors.append(f"h1末尾のIssue番号は（#{number}）の短い表記にする")
                continue
            if issue_number and issue_number_from_github_url(href) != number:
                errors.append(f"Issue番号の表示とリンク先が一致しない: Issue #{number}")
            elif pr_number and pull_number_from_github_url(href) != number:
                errors.append(f"PR番号の表示とリンク先が一致しない: PR #{number}")
            elif not issue_number and not pr_number:
                errors.append("番号リンクにIssueまたはPRの種類を添える")

    if kind == "completion":
        expected_sections = OPENING_SECTIONS + DETAIL_SECTIONS
        if report.sections != expected_sections:
            errors.append("区分は背景・目的・やったこと・完了の根拠・証跡・補足情報の順にする")
        if report.h1_count != 1 or not normalize("".join(report.h1_parts)) or not report.opening_seen_after_title:
            errors.append("正式タイトルのh1を1つ置き、その後に冒頭4区分を置く")
        if expected_issue_titles is None:
            errors.append("一次資料の正式タイトルを --official-title ISSUE番号=正式タイトル で渡す")

        number_anchors = [a for a in links.anchors if "issue-number" in a.get("classes", [])]
        title_numbers = [issue_number_from_github_url(str(anchor.get("href", ""))) for anchor in number_anchors]
        if (
            not report.formal_titles
            or len(report.formal_titles) != len(number_anchors)
            or any(not title for title in report.formal_titles)
        ):
            errors.append("h1にIssue番号リンクと組になった正式タイトルを一度ずつ置く")
        if not title_numbers or any(number is None for number in title_numbers) or len(set(title_numbers)) != len(title_numbers):
            errors.append("h1末尾のIssue番号リンクで対象Issueを一度ずつ示す")
        actual_titles = {
            str(number): title
            for number, title in zip(title_numbers, report.formal_titles)
            if number is not None
        }
        if expected_issue_titles is not None:
            if set(expected_issue_titles) != set(title_numbers):
                errors.append("h1のIssue番号と--official-titleの対象が一致しない")
            for number, title in expected_issue_titles.items():
                if actual_titles.get(number) != normalize(title):
                    errors.append(f"Issue #{number}のh1が一次資料の正式タイトルと一致しない")
        number_targets = [issue_number_from_github_url(str(a.get("href", ""))) for a in number_anchors]
        if (
            not number_anchors
            or any(not a.get("in_h1") for a in number_anchors)
            or number_targets != title_numbers
        ):
            errors.append("h1末尾の（#番号）リンクは直前の正式タイトルと同じ対象を示す")
        expected_h1_sequence = [part for _ in title_numbers for part in ("formal-title", "issue-number")]
        h1_sequence = report.h1_flow
        if h1_sequence != expected_h1_sequence:
            errors.append("h1はプレーンな正式タイトル、その後にIssue番号リンクの順にする")

        background = normalize("".join(report.section_text.get("background", [])))
        background_sentence_count = len(re.findall(r"[。！？]", background))
        if background_sentence_count != 2:
            errors.append("背景は固定サンプルどおり、1段落の2文にする")
        purpose = normalize("".join(report.section_text.get("purpose", [])))
        if report.paragraph_counts.get("background") != 1 or report.paragraph_counts.get("purpose") != 1:
            errors.append("背景と目的は一段落ずつにする")
        if not purpose or "{{" in purpose or not 1 <= len(re.findall(r"[。！？]", purpose)) <= 2:
            errors.append("目的は困りごとへの答えを一段落・1〜2文で示す")

        expected_flow = [("section", section_id) for section_id, _ in OPENING_SECTIONS] + [
            ("opening-note", "opening-note"),
            ("section", "evidence-details"),
            ("section", "supplemental-info"),
        ]
        if report.top_level_flow != expected_flow or report.opening_note_count != 1:
            errors.append("冒頭4区分の直後に一行注記を置き、証跡と補足情報を続ける")
        note = normalize("".join(report.opening_note_text))
        if "未マージ" not in note and "PRなし" not in note:
            errors.append("冒頭注記に未マージPRの番号と状態、またはPRなしを直接書く")
        if "対象外:" not in note or "未実施:" not in note:
            errors.append("冒頭注記に対象外と未実施の項目を直接書く")
        if re.search(r"(?:対象外|未実施):\s*(?:詳しくは)?補足情報(?:に記載|を参照|参照)", note):
            errors.append("冒頭注記を補足情報への誘導だけにしない")
        if "未マージ" in note and not any(pull_number_from_github_url(href) for href in report.opening_note_links):
            errors.append("冒頭注記の未マージPR番号をPRへのリンクにする")

        opening_text = normalize("".join(report.opening_text))
        if len(opening_text) > MAX_OPENING_CHARS:
            errors.append(f"冒頭4区分と注記は{MAX_OPENING_CHARS}字以内にする（現在{len(opening_text)}字）")
        if len(report.work_items) > MAX_OPENING_ITEMS:
            errors.append(f"やったことは{MAX_OPENING_ITEMS}項目以内にする")
        if len(report.completion_items) > MAX_OPENING_ITEMS:
            errors.append(f"完了の根拠は{MAX_OPENING_ITEMS}項目以内にする")
        if not report.work_items:
            errors.append("やったことの変更領域がない")
        if not report.completion_items:
            errors.append("完了の根拠に検証実績がない")
        if report.section_tags.get("work-done", Counter()).get("ul", 0) != 1:
            errors.append("やったことを一つの単純な箇条書きにする")
        if report.section_tags.get("completion-evidence", Counter()).get("ul", 0) != 1:
            errors.append("完了の根拠を一つの単純な箇条書きにする")

        card_ids = {str(card.get("heading_id")) for card in evidence.cards if card.get("heading_id")}
        for item in report.work_items:
            errors.extend(validate_list_item(item, card_ids, "やったことの各項目"))
        for item in report.completion_items:
            errors.extend(validate_list_item(item, card_ids, "完了の根拠の各項目"))
            if item.get("proof_kind") not in VALID_PROOF_KINDS:
                errors.append("完了の根拠に検証の種類を記す")
        completion_links = [
            str(item["links"][0].get("href", "")).removeprefix("#")
            for item in report.completion_items if len(item.get("links", [])) == 1
        ]
        card_order = [str(card.get("heading_id")) for card in evidence.cards]
        if completion_links != card_order:
            errors.append("完了の根拠と証跡カードの数・順序を一致させる")
        if len(report.work_items) > 1:
            work_links = [
                str(item["links"][0].get("href", ""))
                for item in report.work_items if len(item.get("links", [])) == 1
            ]
            if work_links == [f"#{identifier}" for identifier in completion_links]:
                errors.append("変更領域と検証種類を同じ順番・件数で並べない")
        for item in report.completion_items:
            item_links = item.get("links", [])
            if len(item_links) == 1:
                target = str(item_links[0].get("href", "")).removeprefix("#")
                card = next((card for card in evidence.cards if card.get("heading_id") == target), None)
                if card and item.get("proof_kind") != card.get("proof_kind"):
                    errors.append("完了の根拠とリンク先の証跡カードで検証種類が違う")

        if "pull-request-status" not in ids or report.id_section.get("pull-request-status") != "supplemental-info":
            errors.append("補足情報に関係PRの一覧を置く")
        else:
            pr_text = normalize("".join(report.id_text.get("pull-request-status", [])))
            if not re.search(r"未マージ|マージ済み|PRなし", pr_text):
                errors.append("関連PRの状態を示す")
        if "out-of-scope" not in ids or report.id_section.get("out-of-scope") != "supplemental-info":
            errors.append("今回の対象外を補足情報に記録する")
        if "requirement-coverage" not in ids or report.id_section.get("requirement-coverage") != "supplemental-info":
            errors.append("対象Issueの要件と扱いを補足情報に置く")
        elif not any(
            anchor.get("in_h1") is False
            and anchor.get("href")
            and is_primary_source_url(str(anchor.get("href")))
            for anchor in links.anchors
        ):
            warnings.append("対象Issueの要件表に一次資料リンクがあるか人が確認する")

        if visual.visual_change == "true":
            acceptable_visual_evidence = []
            for figure in visual.figures:
                images = figure.get("images", [])
                caption = normalize("".join(figure.get("caption", [])))
                images_are_embedded = bool(images) and all(
                    re.fullmatch(r"data:image/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", str(image.get("src", "")))
                    and normalize(str(image.get("alt", "")))
                    for image in images
                )
                is_comparison = (
                    figure.get("kind") == "comparison"
                    and figure.get("proof_kind") == "visual-comparison"
                    and "変更前" in caption
                    and "変更後" in caption
                )
                is_real_screen = (
                    figure.get("kind") == "screen"
                    and figure.get("proof_kind") == "visual-screen"
                    and bool(caption)
                )
                if images_are_embedded and (is_comparison or is_real_screen):
                    acceptable_visual_evidence.append(figure)
            if not acceptable_visual_evidence:
                errors.append("画面を変える報告には変更前後の比較画像または実画面の証拠画像をHTMLへ埋め込む")

        if "feedback-findings" not in ids:
            errors.append("初見チェックやレビューで出た指摘を記録する欄がない")
        else:
            state = report.id_attrs.get("feedback-findings", {}).get("data-findings")
            text = normalize("".join(report.id_text.get("feedback-findings", [])))
            if state == "none":
                if "指摘なし" not in text or report.feedback_rows:
                    errors.append("指摘がない場合は「指摘なし」と記録する")
            elif state == "present":
                if not report.feedback_rows:
                    errors.append("指摘がある場合は一件ずつ記録する")
                for finding in report.feedback_rows:
                    if finding.get("decision") not in VALID_PO_FEEDBACK_DECISIONS:
                        errors.append("指摘をAI側で棄却せず、POの判断状態を記録する")
                    if not finding.get("text") or not any(is_primary_source_url(str(a.get("href", ""))) for a in finding.get("links", [])):
                        errors.append("各指摘に内容と一次資料の直接リンクを付ける")
            else:
                errors.append("feedback-findingsはnoneまたはpresentを指定する")

        note_claims = OpeningNoteClaimParser()
        note_claims.feed(source)
        if note_claims.has_duplicate_claim():
            warnings.append("一行注記の対象外と未実施に、同じリンク先・対象・行為の記述が重複している")

        errors.extend(evidence.errors)
    elif kind == "milestone":
        if "actions" not in ids:
            errors.append("節目報告には行動欄を残す")
    elif kind == "decision" and action_needed == "true" and "actions" not in ids:
        errors.append("POの行動を求める設定だが行動欄がない")

    visible = " ".join(report.visible_text)
    if BANNED_WORDS.search(visible):
        errors.append("内輪の言葉または曖昧な省略表現がある")
    if BANNED_REFERENCES.search(visible):
        errors.append("離れた箇所を指す省略表現がある")
    if BANNED_STYLE.search(visible):
        errors.append("文体は体言止め・動詞の常体・『である』にそろえる")
    if AI_DONE_CLAIMS.search(visible):
        errors.append("AIによるDone可否の結論案を載せない")

    if report.ids.count("actions") > 1:
        errors.append("行動欄id=actionsが重複している")
    if action_needed == "true" and "actions" not in ids:
        errors.append("POの追加行動を求める設定だが行動欄がない")
    if action_needed == "false" and "actions" in ids:
        errors.append("標準のDone判断だけなら行動欄を作らない")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html_file", type=Path, help="HTML report to check")
    parser.add_argument(
        "--official-title", action="append", default=[], metavar="ISSUE_NUMBER=TITLE",
        help="一次資料から確認した正式タイトル。対象Issueごとに指定する",
    )
    parser.add_argument(
        "--issue-history", type=Path, required=True, metavar="FILE",
        help="作成前に一次資料と照合した、対象Issueの経緯記録",
    )
    parser.add_argument(
        "--require-visual-change", action="store_true",
        help="UI・レイアウト・HTML様式を扱う報告として、視覚変更フラグと埋め込み画像を必須にする",
    )
    args = parser.parse_args()
    try:
        source = args.html_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"検査対象を読めない: {error}", file=sys.stderr)
        return 2

    expected_titles: dict[str, str] = {}
    for value in args.official_title:
        number, separator, title = value.partition("=")
        if not separator or not number.isdigit() or not normalize(title):
            print("正式タイトルは ISSUE_NUMBER=TITLE の形で指定する", file=sys.stderr)
            return 2
        if number in expected_titles:
            print(f"Issue #{number}の正式タイトルが重複している", file=sys.stderr)
            return 2
        expected_titles[number] = title

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    print(f"検査対象のSHA-256: {digest}")
    print(f"経緯記録: {args.issue_history}")
    errors, warnings = validate_structure(
        source,
        expected_titles or None,
        args.issue_history,
        require_visual_change=args.require_visual_change,
    )
    if errors:
        print("構造・形式の検査に失敗:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        for warning in warnings:
            print(f"警告: {warning}", file=sys.stderr)
        return 1
    print(f"固定した3層構造、冒頭{MAX_OPENING_CHARS}字上限、短いリンク、URL、証跡3行（各{MAX_EVIDENCE_ROW_CHARS}字以内）、経緯記録との時系列同期を確認: {args.html_file}")
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
