#!/usr/bin/env python3
"""Check that a PO-facing report keeps the required HTML section skeleton."""

from __future__ import annotations

import argparse
import sys
from html.parser import HTMLParser
from pathlib import Path


REQUIRED_SECTIONS = [
    ("actions", "あなたがすること"),
    ("issue-purpose", "Issue の目的と今回の範囲"),
    ("dod-and-rationale", "DoD とその決め方（目的との対応つき）"),
    ("criterion-results", "条件ごとの結果と証拠（期待状態・確認結果・証拠・3区分）"),
    ("mismatch", "前提と違ったこと"),
    ("overall-conclusion", "総合結論（Done 可否と理由）"),
    ("timeline", "タイムライン（実際に起きた流れ）"),
]


def normalize(value: str) -> str:
    return " ".join(value.split())


class SectionHeadingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.section_ids: list[str | None] = []
        self.headings: list[tuple[str | None, str]] = []
        self.heading_text: list[str] | None = None

    @property
    def current_section_id(self) -> str | None:
        return self.section_ids[-1] if self.section_ids else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "section":
            self.section_ids.append(attributes.get("id"))
        elif tag == "h2":
            self.heading_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2" and self.heading_text is not None:
            self.headings.append((self.current_section_id, normalize("".join(self.heading_text))))
            self.heading_text = None
        elif tag == "section" and self.section_ids:
            self.section_ids.pop()

    def handle_data(self, data: str) -> None:
        if self.heading_text is not None:
            self.heading_text.append(data)


class CardStructureParser(HTMLParser):
    """Check that decision and result cards use a recognizable information structure."""

    MINIMUM_PAIRS = {"decision-card": 2, "result": 2}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[dict[str, int | str | list[str]]] = []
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
        if self.active_cards:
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
                destination = {
                    "label": "labels",
                    "header": "header_labels",
                    "subheading": "subheadings",
                }[kind]
                values = card[destination]
                assert isinstance(values, list)
                values.append(normalize("".join(text_parts)))
                self.current_text = None
        elif tag == "article" and self.active_cards:
            index = self.active_cards.pop()
            card = self.cards[index]
            card_type = str(card["type"])
            pair_count = min(int(card["dt"]), int(card["dd"]))
            labels = card["labels"]
            assert isinstance(labels, list)
            required = self.MINIMUM_PAIRS[card_type]
            if int(card["dl"]):
                valid_structure = (
                    card["dt"] == card["dd"]
                    and pair_count >= required
                    and all(labels)
                    and len(labels) == len(set(labels))
                )
                detail = f"dl={card['dl']}, dt={card['dt']}, dd={card['dd']}, 最低組数={required}"
            else:
                headers = card["header_labels"]
                subheadings = card["subheadings"]
                assert isinstance(headers, list) and isinstance(subheadings, list)
                table_structure = (
                    int(card["tables"]) > 0
                    and int(card["rows"]) >= 2
                    and int(card["headers"]) >= 2
                    and int(card["cells"]) >= 2
                    and all(headers)
                    and len(headers) == len(set(headers))
                )
                heading_structure = (
                    len(subheadings) >= 2
                    and all(subheadings)
                    and len(subheadings) == len(set(subheadings))
                )
                valid_structure = table_structure or heading_structure
                detail = (
                    f"table={card['tables']}, rows={card['rows']}, th={card['headers']}, td={card['cells']}, "
                    f"見出し項目={len(subheadings)}"
                )
            if not valid_structure:
                self.errors.append(f"{card_type} に情報を辿れる構造がありません ({detail})")

    def handle_data(self, data: str) -> None:
        if self.current_text is not None:
            self.current_text[1].append(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html_file", type=Path, help="HTML report to check")
    args = parser.parse_args()

    try:
        source = args.html_file.read_text(encoding="utf-8")
    except OSError as error:
        print(f"検査対象を読めません: {error}", file=sys.stderr)
        return 2
    except UnicodeError as error:
        print(f"検査対象はUTF-8ではありません: {error}", file=sys.stderr)
        return 2

    document = SectionHeadingParser()
    document.feed(source)
    expected = REQUIRED_SECTIONS
    actual = document.headings

    if actual != expected:
        print("必須の見出し・section id・順序がひな形と一致しません。", file=sys.stderr)
        print("期待:", file=sys.stderr)
        for section_id, heading in expected:
            print(f"  #{section_id}: {heading}", file=sys.stderr)
        print("実際:", file=sys.stderr)
        for section_id, heading in actual:
            print(f"  #{section_id or '(idなし)'}: {heading}", file=sys.stderr)
        return 1

    cards = CardStructureParser()
    cards.feed(source)
    if not any(card["type"] == "decision-card" for card in cards.cards):
        cards.errors.append("判断カード（article.decision-card）がありません。")
    if not any(card["type"] == "result" for card in cards.cards):
        cards.errors.append("結果カード（article.result）がありません。")
    if cards.errors:
        print("判断・結果カードの構造を確認できません。", file=sys.stderr)
        for error in cards.errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    print(f"必須7節の見出し・順序と判断・結果カードの情報構造を確認しました: {args.html_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
