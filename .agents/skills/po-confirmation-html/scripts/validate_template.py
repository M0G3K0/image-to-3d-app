#!/usr/bin/env python3
"""Check the structure and links in a PO-facing HTML report."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path


REQUIRED_SECTIONS = [
    ("overall-conclusion", "総合結論"),
    ("overall-picture", "成果物の全体像"),
    ("issue-purpose", "Issue の目的と今回の範囲"),
    ("dod-and-rationale", "DoD とその決め方（目的との対応つき）"),
    ("criterion-results", "条件ごとの結果と証拠"),
    ("mismatch", "前提と違ったこと"),
    ("timeline", "タイムライン（実際に起きた流れ）"),
]
REQUIRED_OVERVIEW_FIELDS = {
    "purpose",
    "deliverables",
    "relationships",
    "confirmed",
    "evidence",
    "decision",
}
REFERENCE_WARNINGS = re.compile(r"上記|前述|上述|前項|前者|後者|先ほど|前の(?:節|項|欄)")
STANDARD_VIEWPORT = "1280x800"


def normalize(value: str) -> str:
    return " ".join(value.split())


class ReportParser(HTMLParser):
    """Collect only facts the structural checker can verify."""

    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section_stack: list[str | None] = []
        self.section_order: list[tuple[str | None, str]] = []
        self.heading: list[str] | None = None
        self.heading_section: str | None = None
        self.body_attrs: dict[str, str | None] = {}
        self.ids: list[str] = []
        self.internal_links: list[str] = []
        self.image_alts: list[str | None] = []
        self.overview_fields: dict[str, list[str]] = {}
        self.active_overview_fields: list[tuple[str, str, int, list[str]]] = []
        self.element_depth = 0
        self.po_decision_text: list[str] = []
        self.po_decision_tag: str | None = None
        self.action_text: list[str] = []
        self.action_tag: str | None = None
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag not in self.VOID_TAGS:
            self.element_depth += 1
        if tag == "body":
            self.body_attrs = attributes
        if "id" in attributes and attributes["id"]:
            self.ids.append(str(attributes["id"]))
        if tag == "section":
            self.section_stack.append(attributes.get("id"))
        elif tag == "h2":
            self.heading = []
            self.heading_section = self.section_stack[-1] if self.section_stack else None
        field = attributes.get("data-overview-field")
        if field and "overall-picture" in self.section_stack:
            field_name = str(field)
            links = self.overview_fields.setdefault(field_name, [])
            self.active_overview_fields.append((field_name, tag, self.element_depth, links))
        if tag == "a":
            href = attributes.get("href") or ""
            if href.startswith("#"):
                self.internal_links.append(href[1:])
                for _, _, _, links in self.active_overview_fields:
                    links.append(href[1:])
        if tag == "img":
            self.image_alts.append(attributes.get("alt"))
        if attributes.get("id") == "po-done-decision":
            self.po_decision_text = []
            self.po_decision_tag = tag
        if attributes.get("id") == "actions":
            self.action_text = []
            self.action_tag = tag

    def handle_endtag(self, tag: str) -> None:
        # Match a field's own opening element, not an identically named nested
        # element. This keeps links later in the field from being missed.
        for index in range(len(self.active_overview_fields) - 1, -1, -1):
            _, field_tag, field_depth, _ = self.active_overview_fields[index]
            if field_tag == tag and field_depth == self.element_depth:
                del self.active_overview_fields[index]
                break
        if tag == "h2" and self.heading is not None:
            self.section_order.append((self.heading_section, normalize("".join(self.heading))))
            self.heading = None
            self.heading_section = None
        if self.po_decision_tag == tag:
            self.po_decision_tag = None
        if self.action_tag == tag:
            self.action_tag = None
        if tag == "section" and self.section_stack:
            self.section_stack.pop()
        if tag not in self.VOID_TAGS and self.element_depth > 0:
            self.element_depth -= 1

    def handle_data(self, data: str) -> None:
        self.text_parts.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.po_decision_tag is not None:
            self.po_decision_text.append(data)
        if self.action_tag is not None:
            self.action_text.append(data)


class CardStructureParser(HTMLParser):
    """Check that decision and result cards expose recognizable structure."""

    MINIMUM_PAIRS = {"decision-card": 2, "result": 2}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, object]] = []
        self.active_cards: list[int] = []
        self.current_text: tuple[str, list[str]] | None = None
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "article":
            classes = (dict(attrs).get("class") or "").split()
            card_type = next((name for name in self.MINIMUM_PAIRS if name in classes), None)
            if card_type:
                self.cards.append({
                    "type": card_type,
                    "dl": 0,
                    "dt": 0,
                    "dd": 0,
                    "labels": [],
                    "tables": 0,
                    "rows": 0,
                    "headers": 0,
                    "cells": 0,
                    "header_labels": [],
                    "subheadings": [],
                })
                self.active_cards.append(len(self.cards) - 1)
        if not self.active_cards:
            return
        card = self.cards[self.active_cards[-1]]
        if tag == "dl":
            card["dl"] = int(card["dl"]) + 1
        elif tag == "dt":
            card["dt"] = int(card["dt"]) + 1
            self.current_text = ("label", [])
        elif tag == "dd":
            card["dd"] = int(card["dd"]) + 1
        elif tag == "table":
            card["tables"] = int(card["tables"]) + 1
        elif tag == "tr":
            card["rows"] = int(card["rows"]) + 1
        elif tag == "th":
            card["headers"] = int(card["headers"]) + 1
            self.current_text = ("header", [])
        elif tag == "td":
            card["cells"] = int(card["cells"]) + 1
        elif tag in {"h4", "h5"}:
            self.current_text = ("subheading", [])

    def handle_endtag(self, tag: str) -> None:
        expected_kind = {"dt": "label", "th": "header", "h4": "subheading", "h5": "subheading"}.get(tag)
        if expected_kind and self.active_cards and self.current_text is not None:
            card = self.cards[self.active_cards[-1]]
            kind, text_parts = self.current_text
            if kind == expected_kind:
                destination = {"label": "labels", "header": "header_labels", "subheading": "subheadings"}[kind]
                values = card[destination]
                assert isinstance(values, list)
                values.append(normalize("".join(text_parts)))
                self.current_text = None
        elif tag == "article" and self.active_cards:
            index = self.active_cards.pop()
            card = self.cards[index]
            card_type = str(card["type"])
            labels = card["labels"]
            assert isinstance(labels, list)
            if int(card["dl"]):
                valid = (
                    card["dt"] == card["dd"]
                    and min(int(card["dt"]), int(card["dd"])) >= self.MINIMUM_PAIRS[card_type]
                    and all(labels)
                    and len(labels) == len(set(labels))
                )
            else:
                headers = card["header_labels"]
                subheadings = card["subheadings"]
                assert isinstance(headers, list) and isinstance(subheadings, list)
                valid = (
                    int(card["tables"]) > 0 and int(card["rows"]) >= 2
                    and int(card["headers"]) >= 2 and int(card["cells"]) >= 2
                    and all(headers) and len(headers) == len(set(headers))
                ) or (len(subheadings) >= 2 and all(subheadings) and len(subheadings) == len(set(subheadings)))
            if not valid:
                self.errors.append(f"{card_type} に情報を辿れる構造がありません")

    def handle_data(self, data: str) -> None:
        if self.current_text is not None:
            self.current_text[1].append(data)


def validate_structure(source: str) -> tuple[list[str], list[str]]:
    report = ReportParser()
    report.feed(source)
    errors: list[str] = []
    warnings: list[str] = []

    actual = report.section_order
    if actual != REQUIRED_SECTIONS:
        errors.append("必須見出し・section id・順序がひな形と一致しない")

    kind = report.body_attrs.get("data-report-kind")
    action_needed = report.body_attrs.get("data-action-needed")
    if kind not in {"completion", "milestone", "decision"}:
        errors.append("bodyのdata-report-kindはcompletion・milestone・decisionのいずれか")
    if action_needed not in {"true", "false"}:
        errors.append("bodyのdata-action-neededはtrueまたはfalse")
    has_action = report.ids.count("actions") == 1
    if report.ids.count("actions") > 1:
        errors.append("行動欄id=actionsが重複している")
    if kind == "completion":
        decision_text = normalize("".join(report.po_decision_text))
        if not decision_text.startswith("PO判断:") or "このIssueをDoneにするか" not in decision_text:
            errors.append("完了確認の冒頭にPO判断行がない")
        if action_needed == "true" and not has_action:
            errors.append("例外的なPO行動を求める設定だが行動欄がない")
        if action_needed == "false" and has_action:
            errors.append("完了確認の標準Done判断だけなのに行動欄がある")
    elif kind == "milestone" and not has_action:
        errors.append("節目報告には従来の行動欄を残す")
    elif kind == "decision" and action_needed == "true" and not has_action:
        errors.append("POの行動を求める設定だが行動欄がない")
    if has_action and "あなたがすること" not in normalize("".join(report.action_text)):
        errors.append("行動欄の見出しがない")

    if report.body_attrs.get("data-standard-viewport") != STANDARD_VIEWPORT:
        errors.append(f"標準画面を{STANDARD_VIEWPORT} CSS pxとして記録していない")
    if "viewport" not in source.lower() or "width=device-width" not in source.lower():
        errors.append("viewport metaがない")

    missing_fields = REQUIRED_OVERVIEW_FIELDS - set(report.overview_fields)
    for field in sorted(missing_fields):
        errors.append(f"全体像に必須項目がない: {field}")
    ids = set(report.ids)
    for field, links in report.overview_fields.items():
        if not links:
            errors.append(f"全体像の項目 {field} から詳細・証拠へのリンクがない")
        for target in links:
            if target not in ids:
                errors.append(f"全体像の項目 {field} のリンク先がない: #{target}")
    for target in report.internal_links:
        if target not in ids:
            errors.append(f"内部リンクの参照先がない: #{target}")
    duplicates = [identifier for identifier, count in Counter(report.ids).items() if count > 1]
    if duplicates:
        errors.append("idが重複している: " + ", ".join(sorted(duplicates)))
    if any(alt is None or not normalize(alt) for alt in report.image_alts):
        errors.append("altがない、または空の画像がある")

    card_parser = CardStructureParser()
    card_parser.feed(source)
    if not any(card["type"] == "decision-card" for card in card_parser.cards):
        card_parser.errors.append("判断カード（article.decision-card）がない")
    if not any(card["type"] == "result" for card in card_parser.cards):
        card_parser.errors.append("結果カード（article.result）がない")
    errors.extend(card_parser.errors)

    for match in sorted(set(REFERENCE_WARNINGS.findall("".join(report.text_parts)))):
        warnings.append(f"参照語を確認: {match}")
    return errors, warnings


def check_overview_fit(html_file: Path) -> tuple[bool, str]:
    """Render the overview at the declared viewport; this is optional for non-browser environments."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "画面収まり検査にはPlaywrightが必要"
    browser_path = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
    try:
        with sync_playwright() as playwright:
            launch = {"headless": True}
            if browser_path:
                launch["executable_path"] = browser_path
            browser = playwright.chromium.launch(**launch)
            page = browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
            page.set_content(html_file.read_text(encoding="utf-8"), wait_until="load")
            overview = page.locator("#overall-picture")
            overview.scroll_into_view_if_needed()
            metrics = overview.evaluate("""el => {
              const r = el.getBoundingClientRect();
              return {height: Math.ceil(r.height), width: Math.ceil(r.width), y: Math.floor(r.y),
                      bottom: Math.ceil(r.bottom), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth};
            }""")
            browser.close()
    except Exception as error:  # browser availability varies by environment
        return False, f"画面収まり検査を実行できない: {error}"
    fits = (
        metrics["height"] <= 800
        and metrics["width"] <= 1280
        and metrics["y"] >= 0
        and metrics["bottom"] <= 800
        and metrics["scrollWidth"] <= metrics["clientWidth"] + 1
    )
    detail = f"全体像 {metrics['width']}×{metrics['height']} CSS px / viewport 1280×800 CSS px"
    return fits, detail


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html_file", type=Path, help="HTML report to check")
    parser.add_argument("--check-overview-fit", action="store_true", help="render and measure the overview at 1280×800 CSS px")
    args = parser.parse_args()
    try:
        source = args.html_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"検査対象を読めない: {error}", file=sys.stderr)
        return 2

    errors, warnings = validate_structure(source)
    if args.check_overview_fit:
        fits, detail = check_overview_fit(args.html_file)
        if not fits:
            errors.append(detail)
        else:
            print(f"画面収まり: {detail}")
    if errors:
        print("構造検査に失敗:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        for warning in warnings:
            print(f"警告: {warning}", file=sys.stderr)
        return 1
    print(f"必須見出し、行動欄、PO判断、全体像、参照先、画像alt、判断・結果カードを確認: {args.html_file}")
    for warning in warnings:
        print(f"警告: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
