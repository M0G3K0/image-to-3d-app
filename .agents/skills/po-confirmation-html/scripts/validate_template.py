#!/usr/bin/env python3
"""Check the structure and form of a PO-facing HTML report."""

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
VALID_PROOF_KINDS = {
    "cause-analysis", "tests-ci", "regeneration-structure", "first-look",
    "visual-comparison", "visual-screen", "other",
}
VALID_PO_FEEDBACK_DECISIONS = {"pending", "accepted_by_po", "rejected_by_po"}
VALID_DOD_DECISIONS = {"満たした", "未達", "未確認"}
BANNED_WORDS = re.compile(r"など|(?<![一-龯々])等(?![一-龯々])|所定の|N個")
AI_DONE_CLAIMS = re.compile(r"Codex.{0,12}(?:Doneにできる|Doneにしてよい|完了にできる|完了にしてよい)")
CURRENT_FACTS_HEADING = re.compile(r"^\s*(#{1,6})\s*現在の確定事項\s*$")
COMPLETION_CONDITIONS_HEADING = re.compile(r"^\s*(#{1,6})\s*(?:確定した\s*)?(?:完了条件|DoD)\s*$", re.IGNORECASE)
COMPLETION_CONDITIONS_LABEL = re.compile(
    r"^(?P<indent>\s*)[-*+]\s*(?:確定した\s*)?(?:完了条件|DoD)\s*[:：]\s*$",
    re.IGNORECASE,
)
MARKDOWN_LIST_ITEM = re.compile(r"^(?P<indent>\s*)(?:[-*+]\s+|\d+[.)．、]\s+)(?P<content>\S.*)$")
REPOSITORY_PATH = re.compile(
    r"(?:^|[\s(`])(?:\.{0,2}/)?(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+"
    r"(?:\.[A-Za-z0-9_.-]+)?(?::\d+)?(?=$|[\s),`])"
)
ROOT_REPOSITORY_PATH = re.compile(
    r"(?:^|[\s(`])(?:AGENTS\.md|README\.md|Makefile|pyproject\.toml|package\.json)"
    r"(?::\d+)?(?=$|[\s),`])"
)
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
INLINE_TAGS = {"a", "b", "em", "i", "q", "span", "strong"}


def normalize(value: str) -> str:
    return " ".join(value.split())


def count_issue_completion_conditions(markdown: str) -> int:
    """Count direct list items under the current Issue's completion conditions."""
    lines = markdown.splitlines()
    current_sections = [
        (index, len(match.group(1)))
        for index, line in enumerate(lines)
        if (match := CURRENT_FACTS_HEADING.match(line))
    ]
    if len(current_sections) != 1:
        raise ValueError("Issue本文に「現在の確定事項」の見出しが一つ必要")

    section_start, section_level = current_sections[0]
    section_end = len(lines)
    for index in range(section_start + 1, len(lines)):
        heading = re.match(r"^\s*(#{1,6})\s+", lines[index])
        if heading and len(heading.group(1)) <= section_level:
            section_end = index
            break
        if re.match(r"^\s*---+\s*$", lines[index]):
            section_end = index
            break
    current_lines = lines[section_start + 1:section_end]

    blocks: list[tuple[str, int, int]] = []
    for index, line in enumerate(current_lines):
        label = COMPLETION_CONDITIONS_LABEL.match(line)
        heading = COMPLETION_CONDITIONS_HEADING.match(line)
        if label:
            blocks.append(("label", index, len(label.group("indent"))))
        elif heading:
            blocks.append(("heading", index, len(heading.group(1))))
    if len(blocks) != 1:
        raise ValueError("「現在の確定事項」に完了条件の区切りが一つ必要")

    kind, marker_index, marker_level = blocks[0]
    list_items: list[tuple[int, int]] = []
    minimum_indent: int | None = None
    for index in range(marker_index + 1, len(current_lines)):
        line = current_lines[index]
        if not line.strip():
            continue
        if re.match(r"^\s*#{1,6}\s+", line):
            break
        item = MARKDOWN_LIST_ITEM.match(line)
        if item:
            indent = len(item.group("indent"))
            if kind == "label" and indent <= marker_level:
                break
            if minimum_indent is None:
                minimum_indent = indent
            if indent == minimum_indent:
                list_items.append((index, indent))
            continue
        if kind == "label" and len(line) - len(line.lstrip()) <= marker_level:
            break
    if not list_items:
        raise ValueError("完了条件の一覧が空、または番号付き・箇条書きでない")
    return len(list_items)


def has_dod_evidence_pointer(text: str, links: list[str]) -> bool:
    if any(urlsplit(href).scheme in {"http", "https"} and urlsplit(href).netloc for href in links):
        return True
    normalized_text = normalize(text)
    return bool(
        re.search(r"https?://\S+", normalized_text)
        or re.search(r"(?<![A-Za-z0-9_])(?:Issue|PR)\s*#\d+(?!\d)", normalized_text)
        or REPOSITORY_PATH.search(normalized_text)
        or ROOT_REPOSITORY_PATH.search(normalized_text)
    )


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
        self.authored_text: list[str] = []
        self.quote_depth = 0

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
        if tag == "blockquote" and section_id != "supplemental-info":
            self.forbidden_elements.append("補足情報以外のblockquote")
        if tag in {"q", "blockquote"}:
            self.quote_depth += 1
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
        elif tag == "table":
            if "requirement-coverage" not in self.section_stack or "dod-coverage" not in classes:
                self.forbidden_elements.append(tag)
        elif tag in {"details", "summary"}:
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
        if tag in {"q", "blockquote"} and self.quote_depth:
            self.quote_depth -= 1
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
            if self.quote_depth == 0:
                self.authored_text.append(data)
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


class DodCoverageParser(HTMLParser):
    """Read the machine-readable DoD tables in the supplemental section."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section_stack: list[str | None] = []
        self.tables: list[dict[str, object]] = []
        self.table: dict[str, object] | None = None
        self.table_depth = 0
        self.table_section_valid = False
        self.in_header = False
        self.current_row: dict[str, object] | None = None
        self.current_cell: dict[str, object] | None = None
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "section":
            self.section_stack.append(attributes.get("id"))
        if tag == "table" and "dod-coverage" in classes:
            if self.table is not None:
                self.errors.append("DoD照合表を入れ子にしない")
            else:
                self.table = {
                    "issue_number": attributes.get("data-issue-number"),
                    "headers": [],
                    "rows": [],
                }
                self.table_section_valid = "requirement-coverage" in self.section_stack
                self.table_depth = 1
        elif tag == "table" and self.table is not None:
            self.table_depth += 1

        if self.table is None:
            return
        if tag == "thead":
            self.in_header = True
        elif tag == "tbody":
            self.in_header = False
        elif tag == "tr":
            if self.current_row is not None:
                self.errors.append("DoD照合表の行を入れ子にしない")
            else:
                self.current_row = {"cells": [], "header": self.in_header}
        elif tag in {"th", "td"} and self.current_row is not None:
            self.current_cell = {
                "tag": tag,
                "classes": classes,
                "text": [],
                "links": [],
            }
        elif tag == "a" and self.current_cell is not None:
            self.current_cell["links"].append(attributes.get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if self.table is not None:
            if tag in {"th", "td"} and self.current_cell is not None and self.current_row is not None:
                self.current_cell["text"] = normalize("".join(self.current_cell["text"]))
                self.current_row["cells"].append(self.current_cell)
                self.current_cell = None
            elif tag == "tr" and self.current_row is not None:
                rows_key = "headers" if self.current_row["header"] else "rows"
                self.table[rows_key].append(self.current_row["cells"])
                self.current_row = None
            elif tag == "thead":
                self.in_header = False
            elif tag == "table":
                self.table_depth -= 1
                if self.table_depth == 0:
                    self.table["section_valid"] = self.table_section_valid
                    self.tables.append(self.table)
                    self.table = None
                    self.in_header = False
                    self.current_row = None
                    self.current_cell = None
        if tag == "section" and self.section_stack:
            self.section_stack.pop()

    def handle_data(self, data: str) -> None:
        if self.current_cell is not None:
            self.current_cell["text"].append(data)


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


def validate_dod_coverage(
    source: str,
    issue_dod_counts: dict[str, int] | None,
    issue_numbers: set[str],
) -> list[str]:
    parser = DodCoverageParser()
    parser.feed(source)
    errors = list(parser.errors)
    tables = parser.tables

    if issue_dod_counts is None:
        errors.append("DoD照合表の件数検査に --issue-body ISSUE_NUMBER=PATH が必要")
        return errors
    if set(issue_dod_counts) != issue_numbers:
        errors.append("--issue-bodyのIssue番号がHTMLの対象Issueと一致しない")

    tables_by_issue: dict[str, list[dict[str, object]]] = {}
    for table in tables:
        number = table.get("issue_number")
        if not isinstance(number, str) or not number.isdigit():
            errors.append("DoD照合表にdata-issue-numberが必要")
            continue
        tables_by_issue.setdefault(number, []).append(table)
        if table.get("section_valid") is not True:
            errors.append(f"Issue #{number}のDoD照合表は補足情報の要件欄に置く")

    for number in sorted(issue_numbers):
        issue_tables = tables_by_issue.get(number, [])
        if not issue_tables:
            errors.append(f"対象Issue #{number}のDoD照合表がない")
        elif len(issue_tables) > 1:
            errors.append(f"Issue #{number}のDoD照合表は一つにする")

    for number in sorted(tables_by_issue):
        if number not in issue_numbers:
            errors.append(f"HTMLの対象外Issue #{number}のDoD照合表がある")
        issue_tables = tables_by_issue[number]
        if len(issue_tables) != 1:
            continue
        table = issue_tables[0]
        header_cells = table.get("headers", [])
        headers = [
            [str(cell.get("text", "")) for cell in row]
            for row in header_cells
        ]
        if headers != [["完了条件", "判定", "根拠"]]:
            errors.append(f"Issue #{number}のDoD照合表の列は完了条件・判定・根拠にする")
        rows = table.get("rows", [])
        if not rows:
            errors.append(f"Issue #{number}のDoD照合表が空")
        expected_count = issue_dod_counts.get(number)
        if expected_count is not None and len(rows) != expected_count:
            errors.append(
                f"Issue #{number}の完了条件数とDoD照合表の行数が一致しない"
                f"（{expected_count}件／{len(rows)}行）"
            )
        for row_number, cells in enumerate(rows, start=1):
            expected_classes = ["dod-condition", "dod-status", "dod-evidence"]
            if len(cells) != 3:
                errors.append(f"Issue #{number}のDoD照合表{row_number}行目に必要な列がない")
                continue
            actual_classes = [
                next((name for name in expected_classes if name in cell.get("classes", [])), "")
                for cell in cells
            ]
            if actual_classes != expected_classes:
                errors.append(f"Issue #{number}のDoD照合表{row_number}行目の列構造が不正")
                continue

            condition, decision, evidence = cells
            if not condition.get("text"):
                errors.append(f"Issue #{number}のDoD照合表{row_number}行目の完了条件が空")
            decision_value = str(decision.get("text", ""))
            if not decision_value:
                errors.append(f"Issue #{number}のDoD照合表{row_number}行目の判定が空")
            elif decision_value not in VALID_DOD_DECISIONS:
                errors.append(
                    f"Issue #{number}のDoD照合表{row_number}行目の判定は"
                    "満たした・未達・未確認のいずれかにする"
                )
            if not evidence.get("text") or not has_dod_evidence_pointer(
                str(evidence.get("text", "")), evidence.get("links", [])
            ):
                errors.append(
                    f"Issue #{number}のDoD照合表{row_number}行目の根拠に"
                    "URL・リポジトリ内パス・Issue/PR参照がない"
                )
    return errors


def validate_structure(
    source: str,
    expected_issue_titles: dict[str, str] | None = None,
    *,
    issue_dod_counts: dict[str, int] | None = None,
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
        errors.extend(
            validate_dod_coverage(
                source,
                issue_dod_counts,
                {number for number in title_numbers if number is not None},
            )
        )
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
        if not re.search(r"未マージ|マージ済み|PRなし", note):
            errors.append("冒頭注記に関連PRの状態（未マージ・マージ済み・PRなし）を直接書く")
        if "対象外:" not in note or "未実施:" not in note:
            errors.append("冒頭注記に対象外と未実施の項目を直接書く")
        if re.search(r"(?:対象外|未実施):\s*(?:詳しくは)?補足情報(?:に記載|を参照|参照)", note):
            errors.append("冒頭注記を補足情報への誘導だけにしない")
        if re.search(r"未マージ|マージ済み", note) and not any(
            pull_number_from_github_url(href) for href in report.opening_note_links
        ):
            errors.append("冒頭注記の関連PR番号をPRへのリンクにする")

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

        if require_visual_change:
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

        errors.extend(evidence.errors)
    elif kind == "milestone":
        if "actions" not in ids:
            errors.append("節目報告には行動欄を残す")
    elif kind == "decision" and action_needed == "true" and "actions" not in ids:
        errors.append("POの行動を求める設定だが行動欄がない")

    authored = " ".join(report.authored_text)
    if BANNED_WORDS.search(authored):
        errors.append("曖昧な省略表現（など・等・所定の・N個）がある")
    if AI_DONE_CLAIMS.search(authored):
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
        "--issue-body", action="append", default=[], metavar="ISSUE_NUMBER=PATH",
        help="GitHubから取得してローカルに保存したIssue本文。対象Issueごとに指定する",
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

    issue_dod_counts: dict[str, int] = {}
    for value in args.issue_body:
        number, separator, path_text = value.partition("=")
        if not separator or not number.isdigit() or not path_text:
            print("Issue本文は ISSUE_NUMBER=PATH の形で指定する", file=sys.stderr)
            return 2
        if number in issue_dod_counts:
            print(f"Issue #{number}の本文入力が重複している", file=sys.stderr)
            return 2
        try:
            issue_body = Path(path_text).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            print(f"Issue #{number}の本文を読めない: {error}", file=sys.stderr)
            return 2
        try:
            issue_dod_counts[number] = count_issue_completion_conditions(issue_body)
        except ValueError as error:
            print(f"Issue #{number}の完了条件を数えられない: {error}", file=sys.stderr)
            return 2

    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    print(f"検査対象のSHA-256: {digest}")
    errors, warnings = validate_structure(
        source,
        expected_titles or None,
        issue_dod_counts=issue_dod_counts or None,
        require_visual_change=args.require_visual_change,
    )
    if errors:
        print("構造・形式の検査に失敗:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        for warning in warnings:
            print(f"警告: {warning}", file=sys.stderr)
        return 1
    print(
        f"固定した3層構造、DoD照合表、冒頭{MAX_OPENING_CHARS}字上限、"
        f"短いリンク、URL、証跡3行（各{MAX_EVIDENCE_ROW_CHARS}字以内）を確認: {args.html_file}"
    )
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
