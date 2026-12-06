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


class ResultFieldParser(HTMLParser):
    """Check that result cards do not duplicate their required field labels."""

    REQUIRED_FIELDS = ("確認方法", "証拠", "Issue側の照合記録・添付")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.result_counts: list[dict[str, int]] = []
        self.result_card_count = 0
        self.strong_text: list[str] | None = None
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "article":
            classes = (dict(attrs).get("class") or "").split()
            if "result" in classes:
                self.result_counts.append({field: 0 for field in self.REQUIRED_FIELDS})
                self.result_card_count += 1
        elif tag == "strong" and self.result_counts:
            self.strong_text = []

    def handle_data(self, data: str) -> None:
        if self.strong_text is not None:
            self.strong_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "strong" and self.strong_text is not None:
            label = normalize("".join(self.strong_text)).rstrip(":：")
            if label in self.REQUIRED_FIELDS and self.result_counts:
                self.result_counts[-1][label] += 1
            self.strong_text = None
        elif tag == "article" and self.result_counts:
            counts = self.result_counts.pop()
            missing_or_repeated = [f"{field}={count}" for field, count in counts.items() if count != 1]
            if missing_or_repeated:
                self.errors.append("結果カードの必須欄は各1つ必要です: " + ", ".join(missing_or_repeated))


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

    fields = ResultFieldParser()
    fields.feed(source)
    if fields.result_card_count == 0:
        fields.errors.append("結果カード（article.result）がありません。")
    if fields.errors:
        print("結果カードの項目を確認できません。", file=sys.stderr)
        for error in fields.errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    print(f"必須7節の見出し・順序と結果カードの必須欄を確認しました: {args.html_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
