"""Regression examples for the PO confirmation HTML structural checker."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_template  # noqa: E402


def make_report(
    *,
    action: bool = False,
    action_flag: bool | None = None,
    bad_link: bool = False,
    bad_record_link: bool = False,
    bad_card_rows: bool = False,
    duplicate_id: bool = False,
    empty_alt: bool = False,
    wrong_section_order: bool = False,
    background_sentences: int = 2,
    missing_title: bool = False,
    bad_work_item: bool = False,
    missing_card: bool = False,
    hidden_content: bool = False,
    banned_word: bool = False,
    ai_done_claim: bool = False,
) -> str:
    flag = action if action_flag is None else action_flag
    title = "" if missing_title else '<li class="issue-title">Issue #235: 確認HTMLの形と証拠を直す</li>'
    work = "画面の証拠を本文に置き、根拠をすぐ読める形にした。"
    if bad_work_item:
        work = "画面の証拠を置いた。さらに根拠を整理した。"
    background = "人が結果を少ない手間で判断できることが大切だ。旧版は説明が長く、必要な内容を探しにくかった。"
    if background_sentences == 1:
        background = "人が結果を少ない手間で判断できることが大切だ。"
    elif background_sentences == 3:
        background += "作業が続くほど困りごとが増えた。"
    link = "#missing" if bad_link else "#evidence-1"
    record = "記録" if bad_record_link else '<a href="https://github.com/example/repo/issues/235">Issue #235の確認記録</a>'
    extra_label = '<dt>補足</dt><dd>不要な行</dd>' if bad_card_rows else ""
    card_id = ' id="same"' if duplicate_id else ""
    extra_card = "" if missing_card else (
        f'<article class="evidence-card"{card_id}>'
        f'<h3 id="evidence-1">自動チェックでリンク切れがないか</h3>'
        f'<dl><dt>やり方</dt><dd>検査器を実行した</dd>'
        f'<dt>結果</dt><dd>通過</dd>'
        f'<dt>記録</dt><dd>{record}</dd>{extra_label}</dl></article>'
    )
    if duplicate_id and extra_card:
        extra_card = extra_card.replace('<h3 id="evidence-1">', '<span id="same"></span><h3 id="evidence-1">')
    action_html = (
        '<aside id="actions"><h3>あなたがすること</h3><p>期限までに選択肢を選ぶ</p></aside>'
        if action else ""
    )
    sections = [
        ("background", "背景", f"<p>{background}</p>"),
        ("purpose", "目的", f'<ul id="issue-titles">{title}</ul><p>完了報告を読みやすくする。</p>'),
        ("work-done", "やったこと", f"<ul><li>{work}</li></ul>"),
        ("completion-evidence", "完了の根拠", f'<ul><li><a href="{link}">検査結果を確かめる</a></li></ul>{action_html}'),
        ("evidence-details", "証跡", extra_card),
        ("supplemental-info", "補足情報", '<p id="po-done-decision">PO判断: このIssueをDoneにするか</p><p>PRの状態と役割</p>'),
    ]
    if wrong_section_order:
        sections[0], sections[1] = sections[1], sections[0]
    section_html = "".join(
        f'<section id="{identifier}"><h2>{heading}</h2>{contents}</section>'
        for identifier, heading, contents in sections
    )
    hidden = "<details><summary>補足</summary>隠れた情報</details>" if hidden_content else ""
    banned = "確認したなどの記述" if banned_word else ""
    claim = "Codexの見立てはDoneにできる。" if ai_done_claim else ""
    return (
        '<!doctype html><html lang="ja"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        f'<body data-report-kind="completion" data-action-needed="{str(flag).lower()}">'
        f'<header><h1>Issue #235 完了確認</h1></header><main>{section_html}{hidden}{banned}{claim}</main></body></html>'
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

    def test_conditional_action_is_allowed_inside_completion_evidence(self) -> None:
        self.assert_valid(make_report(action=True))

    def test_standard_done_only_report_rejects_action_field(self) -> None:
        self.assert_invalid_with(
            make_report(action=True, action_flag=False),
            "標準のDone判断だけなのに行動欄がある",
        )

    def test_special_action_requires_action_field(self) -> None:
        self.assert_invalid_with(
            make_report(action=False, action_flag=True),
            "特別なPOの行動を求める設定だが行動欄がない",
        )

    def test_opening_sections_must_be_in_order(self) -> None:
        self.assert_invalid_with(make_report(wrong_section_order=True), "4区分が")

    def test_background_must_have_two_sentences(self) -> None:
        self.assert_invalid_with(make_report(background_sentences=1), "背景は")
        self.assert_invalid_with(make_report(background_sentences=3), "背景は")

    def test_official_issue_title_must_be_present(self) -> None:
        self.assert_invalid_with(make_report(missing_title=True), "正式タイトル")

    def test_every_issue_in_heading_needs_a_formal_title(self) -> None:
        source = make_report().replace("Issue #235 完了確認", "Issue #235・#236 完了確認")
        self.assert_invalid_with(source, "正式タイトル見出し")

    def test_work_items_must_be_one_short_sentence(self) -> None:
        self.assert_invalid_with(make_report(bad_work_item=True), "1文で書く")

    def test_evidence_index_and_cards_must_match(self) -> None:
        self.assert_invalid_with(make_report(missing_card=True), "1対1で対応")

    def test_multiple_evidence_cards_match_in_order(self) -> None:
        source = make_report()
        source = source.replace(
            '<li><a href="#evidence-1">検査結果を確かめる</a></li>',
            '<li><a href="#evidence-1">検査結果を確かめる</a></li>'
            '<li><a href="#evidence-2">画面の変化を確かめる</a></li>',
        )
        second = (
            '<article class="evidence-card"><h3 id="evidence-2">画面の変化が分かるか</h3>'
            '<dl><dt>やり方</dt><dd>変更前後を比べた</dd><dt>結果</dt><dd>差を確認した</dd>'
            '<dt>記録</dt><dd><a href="https://github.com/example/repo/issues/236">Issue #236の記録</a></dd></dl></article>'
        )
        source = source.replace('</section><section id="supplemental-info">', second + '</section><section id="supplemental-info">')
        self.assert_valid(source)

    def test_old_summary_sections_are_rejected(self) -> None:
        source = make_report().replace(
            '<section id="supplemental-info">',
            '<section id="overall-picture"><h2>成果物の全体像</h2></section>'
            '<section id="supplemental-info">',
        )
        self.assert_invalid_with(source, "区分が必須の6つ")

    def test_broken_evidence_link_fails(self) -> None:
        self.assert_invalid_with(make_report(bad_link=True), "参照先がない")

    def test_evidence_card_has_exact_three_rows(self) -> None:
        self.assert_invalid_with(make_report(bad_card_rows=True), "3行にする")

    def test_evidence_record_row_needs_primary_source_link(self) -> None:
        self.assert_invalid_with(make_report(bad_record_link=True), "記録行に根拠リンク")

    def test_duplicate_ids_fail(self) -> None:
        self.assert_invalid_with(make_report(duplicate_id=True), "idが重複")

    def test_empty_image_alt_fails(self) -> None:
        source = make_report().replace("</main>", '<img src="x.png" alt=""></main>')
        self.assert_invalid_with(source, "altがない")

    def test_hidden_content_is_rejected(self) -> None:
        self.assert_invalid_with(make_report(hidden_content=True), "details・summary")

    def test_vague_words_are_rejected(self) -> None:
        self.assert_invalid_with(make_report(banned_word=True), "曖昧な省略")

    def test_ai_done_claim_is_rejected(self) -> None:
        self.assert_invalid_with(make_report(ai_done_claim=True), "AIによるDone可否")

    def test_milestone_keeps_action_field(self) -> None:
        source = (
            '<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>'
            '<body data-report-kind="milestone" data-action-needed="false">'
            '<div id="actions"><h2>あなたがすること</h2><p>なし</p></div></body></html>'
        )
        errors, _ = validate_template.validate_structure(source)
        self.assertEqual([], errors)

    def test_template_has_no_old_summary_and_uses_nonfixed_card_ids(self) -> None:
        template = Path(__file__).resolve().parents[1] / "assets" / "confirmation.html"
        source = template.read_text(encoding="utf-8")
        self.assertNotIn('id="overall-picture"', source)
        self.assertNotIn('id="overall-conclusion"', source)
        self.assertNotRegex(source, r'<article[^>]+id="evidence-')
        self.assertIn('class="evidence-card"', source)
        self.assertIn('id="supplemental-info"', source)


if __name__ == "__main__":
    unittest.main()
