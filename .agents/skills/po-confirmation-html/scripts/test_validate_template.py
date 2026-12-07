"""Regression examples for the PO confirmation HTML structural checker."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_template  # noqa: E402


FIELDS = ("purpose", "deliverables", "relationships", "confirmed", "evidence", "decision")


def make_report(
    *,
    field_scope: str = "overview",
    nested_purpose: bool = False,
    bad_overview_link: bool = False,
    action: bool = False,
    empty_alt: bool = False,
    duplicate_id: bool = False,
    wrong_order: bool = False,
    broken_result_card: bool = False,
) -> str:
    fields = []
    for field in FIELDS:
        target = "missing-target" if bad_overview_link and field == "purpose" else "issue-purpose"
        link = f'<a href="#{target}">詳細</a>'
        if nested_purpose and field == "purpose":
            # The link comes after a nested same-tag element. An early close
            # must not end collection for the outer data-overview-field.
            fields.append(
                '<div data-overview-field="purpose">目的<div>入れ子</div>'
                f'{link}</div>'
            )
        else:
            fields.append(f'<div data-overview-field="{field}">{link}</div>')
    overview_fields = "".join(fields)
    if field_scope == "outside":
        overview_fields = "<p>全体像の表は空</p>"
        outside_fields = "".join(fields)
    else:
        outside_fields = ""

    result_cards = []
    for number in range(2):
        card_id = ' id="duplicate"' if duplicate_id else ""
        subheadings = "<h4>確認</h4>" if broken_result_card else "<h4>確認</h4><h4>証拠</h4>"
        result_cards.append(f'<article class="result"{card_id}>{subheadings}</article>')

    action_section = (
        '<div id="actions"><h3>あなたがすること</h3><p>行動</p></div>'
        if action else ""
    )
    result_decision = '<p id="report-decision">結論</p>'
    if wrong_order:
        sections = [
            ('overall-picture', '成果物の全体像', overview_fields),
            ('overall-conclusion', '総合結論', f'<p id="po-done-decision">PO判断: このIssueをDoneにするか</p>{result_decision}{action_section}'),
        ]
        sections += [
            ('issue-purpose', 'Issue の目的と今回の範囲', f'{outside_fields}<p>目的</p>'),
            ('dod-and-rationale', 'DoD とその決め方（目的との対応つき）', '<article class="decision-card"><dl><dt>結論</dt><dd>理由</dd><dt>根拠</dt><dd>一次資料</dd></dl></article>'),
            ('criterion-results', '条件ごとの結果と証拠', "".join(result_cards)),
            ('mismatch', '前提と違ったこと', '<p>なし</p>'),
            ('timeline', 'タイムライン（実際に起きた流れ）', '<ol><li>出来事</li></ol>'),
        ]
    else:
        sections = [
            ('overall-conclusion', '総合結論', f'<p id="po-done-decision">PO判断: このIssueをDoneにするか</p>{result_decision}{action_section}'),
            ('overall-picture', '成果物の全体像', overview_fields),
            ('issue-purpose', 'Issue の目的と今回の範囲', f'{outside_fields}<p>目的</p>'),
            ('dod-and-rationale', 'DoD とその決め方（目的との対応つき）', '<article class="decision-card"><dl><dt>結論</dt><dd>理由</dd><dt>根拠</dt><dd>一次資料</dd></dl></article>'),
            ('criterion-results', '条件ごとの結果と証拠', "".join(result_cards)),
            ('mismatch', '前提と違ったこと', '<p>なし</p>'),
            ('timeline', 'タイムライン（実際に起きた流れ）', '<ol><li>出来事</li></ol>'),
        ]

    body = ''.join(
        f'<section id="{section_id}"><h2>{heading}</h2>{content}</section>'
        for section_id, heading, content in sections
    )
    image_alt = "" if empty_alt else "確認画像"
    return (
        '<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        '<body data-report-kind="completion" data-action-needed="'
        f'{str(action).lower()}" data-standard-viewport="1280x800">'
        f'{body}<img src="data:image/png;base64,AA==" alt="{image_alt}"></body></html>'
    )


class ValidateTemplateRegressionTests(unittest.TestCase):
    def assert_valid(self, source: str) -> None:
        errors, _ = validate_template.validate_structure(source)
        self.assertEqual([], errors)

    def assert_invalid_with(self, source: str, expected: str) -> None:
        errors, _ = validate_template.validate_structure(source)
        self.assertTrue(any(expected in error for error in errors), errors)

    def test_complete_report_passes(self) -> None:
        self.assert_valid(make_report())

    def test_nested_same_tag_field_collects_later_link(self) -> None:
        self.assert_valid(make_report(nested_purpose=True))

    def test_fields_outside_overview_do_not_satisfy_overview(self) -> None:
        source = make_report(field_scope="outside")
        errors, _ = validate_template.validate_structure(source)
        missing = [error for error in errors if error.startswith("全体像に必須項目がない:")]
        self.assertEqual(len(FIELDS), len(missing), errors)

    def test_broken_overview_link_fails(self) -> None:
        self.assert_invalid_with(make_report(bad_overview_link=True), "全体像の項目 purpose のリンク先がない")

    def test_multiple_result_cards_copied_from_template_pass(self) -> None:
        template_path = Path(__file__).resolve().parents[1] / "assets" / "confirmation.html"
        template = template_path.read_text(encoding="utf-8")
        self.assertNotIn('id="criterion-result-1"', template)
        start = template.index('<article class="result">')
        end = template.index('</article>', start) + len('</article>')
        card = template[start:end]
        self.assertNotRegex(card, r'\bid=')
        two_cards = template[:start] + card + card + template[end:]
        two_cards = two_cards.replace("{{completion_milestone_or_decision}}", "completion")
        two_cards = two_cards.replace("{{true_or_false}}", "false")
        two_cards = two_cards.replace("{{yes_or_no}}", "Done")
        two_cards = re.sub(r'\s*<div id="actions".*?</div>', "", two_cards, flags=re.DOTALL)
        self.assert_valid(two_cards)

    def test_duplicate_ids_fail(self) -> None:
        self.assert_invalid_with(make_report(duplicate_id=True), "idが重複している")

    def test_empty_image_alt_fails(self) -> None:
        self.assert_invalid_with(make_report(empty_alt=True), "altがない、または空の画像")

    def test_standard_completion_rejects_action_field(self) -> None:
        source = make_report(action=True).replace('data-action-needed="true"', 'data-action-needed="false"')
        self.assert_invalid_with(source, "標準Done判断だけなのに行動欄がある")

    def test_special_completion_requires_action_field(self) -> None:
        source = make_report().replace('data-action-needed="false"', 'data-action-needed="true"')
        self.assert_invalid_with(source, "例外的なPO行動を求める設定だが行動欄がない")

    def test_wrong_section_order_fails(self) -> None:
        self.assert_invalid_with(make_report(wrong_order=True), "必須見出し・section id・順序")

    def test_unstructured_result_card_fails(self) -> None:
        self.assert_invalid_with(make_report(broken_result_card=True), "result に情報を辿れる構造がありません")


if __name__ == "__main__":
    unittest.main()
