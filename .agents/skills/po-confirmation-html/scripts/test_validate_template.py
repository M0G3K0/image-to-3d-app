#!/usr/bin/env python3
"""Regression tests for the fixed-form completion HTML checker."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from validate_template import (
    extract_history_timeline,
    is_primary_source_url,
    validate_history_file,
    validate_structure,
)


TITLE = "確認HTMLの作り方"
ROOT = "https://github.com/M0G3K0/image-to-3d-app"
ISSUE = f"{ROOT}/issues/120"
COMMENT = f"{ISSUE}#issuecomment-7345378076"
COMMENT2 = f"{ISSUE}#issuecomment-7345378077"
PR = f"{ROOT}/pull/257"


def valid_history() -> str:
    return f"""---
issue: 120
coverage_status: complete
coverage_start: issue-39
coverage_end: 2026-12-11
checked_sources: issue-body, all-comments, predecessor-issues, related-prs
comment_counts: "120=2/2"
issue_comment_count: 2
latest_comment_id: 7620000000
checked_at: 2026-12-11
---
# 履歴
[Issue](https://github.com/M0G3K0/image-to-3d-app/issues/120)

| 日時 | 出来事 | 一次資料 |
|---|---|---|
| 2026-12-10 | 最初の記録を確認した。 | [記録1]({COMMENT}) |
| 2026-12-11 | 次の記録を確認した。 | [記録2]({COMMENT2}) |
"""


def card(number: int, kind: str, source: str = COMMENT, result: str = "変更点を確認した。") -> str:
    return f"""<article class="evidence-card">
  <h3 id="evidence-{number}" data-proof-kind="{kind}">確認した内容</h3>
  <dl>
    <dt>やり方</dt><dd>正本と一次資料を照合した。</dd>
    <dt>結果</dt><dd>{result}</dd>
    <dt>記録</dt><dd><a href="{source}">Issueの記録</a></dd>
  </dl>
</article>"""


def make_report(
    *,
    background: str = "人が結果を短時間で確かめられる必要がある。様式が記憶に頼っていた。",
    purpose: str = f'<a href="{ROOT}/issues/39">Issue #39</a>で決まった役割を引き継ぎ、正本からHTMLを作る。',
    work_items: str | None = None,
    completion_items: str | None = None,
    cards: str | None = None,
    note: str | None = None,
    title: str = TITLE,
    sections: str | None = None,
    feedback: str = '<ul id="feedback-findings" data-findings="none"><li>指摘なし</li></ul>',
    supplemental: str | None = None,
    visual_change: str = "false",
) -> str:
    if work_items is None:
        work_items = '<li class="work-item">ひな形の区分を固定した。 <a href="#evidence-1">[証跡1]</a></li>'
    if completion_items is None:
        completion_items = '<li class="completion-item" data-proof-kind="other">対象Issueの要件を照合した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>'
    if cards is None:
        cards = card(1, "other") + card(2, "tests-ci")
    if note is None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: <a href="{ROOT}/issues/156">Issue #156</a>の保存ルール。未実施: ブラウザー表示。'
    if sections is None:
        sections = f'''<section id="background"><h2>背景</h2><p>{background}</p></section>
<section id="purpose"><h2>目的</h2><p>{purpose}</p></section>
<section id="work-done"><h2>やったこと</h2><ul id="work-items">{work_items}</ul></section>
<section id="completion-evidence"><h2>完了の根拠</h2><ul>{completion_items}</ul></section>
<p id="opening-note">{note}</p>
<section id="evidence-details"><h2>証跡</h2>{cards}</section>'''
    if supplemental is None:
        supplemental = f'''<section id="supplemental-info"><h2>補足情報</h2>
<p id="po-done-decision">PO判断: このIssueをDoneにするか</p>
<div id="pull-request-status"><h3>関係するPR</h3><ul><li><a href="{PR}">PR #257</a>は未マージ。</li></ul></div>
<p id="out-of-scope">今回の対象外: <a href="{ROOT}/issues/156">Issue #156</a>の保存ルール。</p>
<section id="requirement-coverage"><h3>対象Issueの要件と扱い</h3><ul><li><a href="{ISSUE}">Issue #120の要件</a>: 記録から作る。扱いと理由: 対応した。</li></ul></section>
<dl><dt>役割</dt><dd>依頼者と作成者が確認した。</dd></dl>
<h3>初見チェックやレビューで出た指摘</h3>{feedback}
<h3>実際に起きたこと</h3><ol>
<li><time datetime="2026-12-10">2026-12-10</time> — 最初の記録。 <a href="{COMMENT}">記録1</a></li>
<li><time datetime="2026-12-11">2026-12-11</time> — 次の記録。 <a href="{COMMENT2}">記録2</a></li>
</ol>
</section>'''
    return f'''<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title></head>
<body data-report-kind="completion" data-action-needed="false" data-visual-change="{visual_change}">
<header><h1 id="report-title"><span class="formal-title">{title}</span>（<a class="issue-number" href="{ISSUE}">#120</a>）</h1></header>
<main>{sections}{supplemental}</main></body></html>'''


class ValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.history = Path(self.temp_dir.name) / "120-history.md"
        self.history.write_text(valid_history(), encoding="utf-8")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def inspect(self, html: str, title: str | None = TITLE) -> list[str]:
        titles = {"120": title} if title is not None else None
        errors, _warnings = validate_structure(html, titles, self.history)
        return errors

    def inspect_result(self, html: str, title: str | None = TITLE) -> tuple[list[str], list[str]]:
        titles = {"120": title} if title is not None else None
        return validate_structure(html, titles, self.history)

    def assert_rejected(self, html: str, expected: str | None = None) -> None:
        errors = self.inspect(html)
        self.assertTrue(errors, "report unexpectedly passed")
        if expected:
            self.assertTrue(any(expected in error for error in errors), errors)

    def test_001_valid_fixed_form_passes(self) -> None:
        self.assertEqual([], self.inspect(make_report()))

    def test_002_history_file_is_required(self) -> None:
        errors = validate_history_file(None)
        self.assertTrue(any("--issue-history" in item for item in errors))

    def test_003_history_file_must_exist(self) -> None:
        errors = validate_history_file(Path(self.temp_dir.name) / "missing.md")
        self.assertTrue(errors)

    def test_004_history_requires_frontmatter(self) -> None:
        self.history.write_text("# 履歴\n" + ISSUE, encoding="utf-8")
        self.assert_rejected(make_report(), "YAMLヘッダー")

    def test_005_history_must_be_marked_complete(self) -> None:
        self.history.write_text(valid_history().replace("coverage_status: complete", "coverage_status: draft"), encoding="utf-8")
        self.assert_rejected(make_report(), "coverage_status: complete")

    def test_006_history_must_cover_all_source_types(self) -> None:
        self.history.write_text(valid_history().replace("related-prs", ""), encoding="utf-8")
        self.assert_rejected(make_report(), "前身Issue・関連PR")

    def test_007_history_requires_period(self) -> None:
        self.history.write_text(valid_history().replace("coverage_end: 2026-12-11", "coverage_end: ongoing"), encoding="utf-8")
        self.assert_rejected(make_report(), "開始点と終了日")

    def test_104_history_requires_comment_sync_metadata(self) -> None:
        self.history.write_text(valid_history().replace("latest_comment_id: 7620000000\n", ""), encoding="utf-8")
        self.assert_rejected(make_report(), "最新コメントID")

    def test_105_history_comment_counts_must_be_synchronized(self) -> None:
        self.history.write_text(valid_history().replace('comment_counts: "120=2/2"', 'comment_counts: "120=1/2"'), encoding="utf-8")
        self.assert_rejected(make_report(), "コメント確認件数が一致しない")

    def test_106_history_table_column_change_stops_timeline_extraction(self) -> None:
        self.history.write_text(valid_history().replace("| 日時 | 出来事 | 一次資料 |", "| Date | Event | Source |"), encoding="utf-8")
        self.assert_rejected(make_report(), "日付つき行がない")

    def test_008_history_must_name_target_issue(self) -> None:
        self.history.write_text(valid_history().replace("issue: 120", "issue: 39"), encoding="utf-8")
        self.assert_rejected(make_report(), "対象IssueがHTMLの対象と一致しない")

    def test_009_history_requires_primary_source_link(self) -> None:
        self.history.write_text(valid_history().replace(ISSUE, "https://example.com/issue"), encoding="utf-8")
        self.assert_rejected(make_report(), "一次資料への直接リンク")

    def test_098_history_timeline_extracts_all_dated_rows_in_date_order(self) -> None:
        events, errors = extract_history_timeline(valid_history())
        self.assertEqual([], errors)
        self.assertEqual(["2026-12-10", "2026-12-11"], [event.date for event in events])
        self.assertEqual([(COMMENT,), (COMMENT2,)], [event.source_urls for event in events])

    def test_099_timeline_row_count_must_match_history(self) -> None:
        html = make_report().replace('<li><time datetime="2026-12-11">2026-12-11</time> — 次の記録。 <a href="' + COMMENT2 + '">記録2</a></li>', "")
        self.assert_rejected(html, "行数が一致しない")

    def test_100_timeline_must_be_in_ascending_date_order(self) -> None:
        html = make_report()
        row_1 = f'<li><time datetime="2026-12-10">2026-12-10</time> — 最初の記録。 <a href="{COMMENT}">記録1</a></li>'
        row_2 = f'<li><time datetime="2026-12-11">2026-12-11</time> — 次の記録。 <a href="{COMMENT2}">記録2</a></li>'
        html = html.replace(row_1 + "\n" + row_2, row_2 + "\n" + row_1)
        self.assert_rejected(html, "日付の昇順")

    def test_101_timeline_primary_source_urls_must_match(self) -> None:
        html = make_report().replace(COMMENT2, COMMENT)
        self.assert_rejected(html, "一次資料URLが経緯記録と一致しない")

    def test_102_opening_note_duplicate_claim_warns(self) -> None:
        duplicate = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: <a href="{ISSUE}">Issue #120</a>のDone判断。未実施: <a href="{ISSUE}">Issue #120</a>のDone判断。'
        errors, warnings = self.inspect_result(make_report(note=duplicate))
        self.assertEqual([], errors)
        self.assertTrue(any("同じリンク先・対象・行為" in warning for warning in warnings))

    def test_103_opening_note_same_link_different_claim_does_not_warn(self) -> None:
        distinct = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: <a href="{ISSUE}">Issue #120</a>のDone判断。未実施: <a href="{ISSUE}">Issue #120</a>のブラウザー表示確認。'
        errors, warnings = self.inspect_result(make_report(note=distinct))
        self.assertEqual([], errors)
        self.assertFalse(any("同じリンク先・対象・行為" in warning for warning in warnings))

    def test_010_official_title_input_is_required(self) -> None:
        self.assertIn("--official-title", " ".join(self.inspect(make_report(), None)))

    def test_011_official_title_must_match(self) -> None:
        errors, _ = validate_structure(make_report(), {"120": "別の正式タイトル"}, self.history)
        self.assertTrue(any("正式タイトルと一致しない" in item for item in errors))

    def test_012_h1_must_be_present(self) -> None:
        self.assert_rejected(make_report().replace("<h1 id=\"report-title\">", "<h2 id=\"report-title\">").replace("</h1>", "</h2>"), "正式タイトルのh1")

    def test_013_issue_number_link_must_follow_title(self) -> None:
        original = f'<span class="formal-title">{TITLE}</span>（<a class="issue-number" href="{ISSUE}">#120</a>）'
        reordered = f'<a class="issue-number" href="{ISSUE}">#120</a> <span class="formal-title">{TITLE}</span>'
        html = make_report().replace(original, reordered)
        self.assert_rejected(html, "h1はプレーンな正式タイトル")

    def test_014_title_url_must_be_target_issue(self) -> None:
        html = make_report().replace(f'class="issue-number" href="{ISSUE}"', f'class="issue-number" href="{ROOT}/issues/39"')
        self.assert_rejected(html, "Issue番号と--official-title")

    def test_015_background_requires_two_sentences(self) -> None:
        self.assert_rejected(make_report(background="困りごとがある。"), "背景は固定サンプル")

    def test_016_background_rejects_three_sentences(self) -> None:
        self.assert_rejected(make_report(background="困りごとがある。仕組みがない。確認が難しい。"), "背景は固定サンプル")

    def test_017_background_must_be_one_paragraph(self) -> None:
        html = make_report().replace("様式が記憶に頼っていた。</p>", "様式が記憶に頼っていた。</p><p>別の文。</p>")
        self.assert_rejected(html, "背景と目的は一段落")

    def test_018_purpose_requires_a_sentence(self) -> None:
        self.assert_rejected(make_report(purpose=""), "目的は困りごとへの答え")

    def test_019_purpose_rejects_three_sentences(self) -> None:
        self.assert_rejected(make_report(purpose="目的がある。仕組みを作る。別のことも行う。"), "目的は困りごとへの答え")

    def test_020_opening_rejects_subheading(self) -> None:
        html = make_report().replace("<p>人が結果", "<h3>追加説明</h3><p>人が結果")
        self.assert_rejected(html, "冒頭区分内のh3")

    def test_021_opening_rejects_nested_section(self) -> None:
        html = make_report().replace("<p>人が結果", "<section><p>人が結果").replace("様式が記憶に頼っていた。</p>", "様式が記憶に頼っていた。</p></section>")
        self.assert_rejected(html, "入れ子区分")

    def test_022_opening_rejects_table(self) -> None:
        html = make_report().replace("<p>人が結果", "<table><tr><td>人が結果</td></tr></table><p>人が結果")
        self.assert_rejected(html, "表・隠し要素")

    def test_023_opening_rejects_extra_block(self) -> None:
        html = make_report().replace("<p>人が結果", "<div>補足</div><p>人が結果")
        self.assert_rejected(html, "冒頭区分内のdiv")

    def test_024_sections_must_be_in_fixed_order(self) -> None:
        html = make_report().replace('<section id="purpose">', '<section id="temp-purpose">').replace('</section>\n<section id="work-done">', '</section>\n<section id="purpose">', 1).replace('<section id="temp-purpose">', '<section id="work-done">', 1)
        self.assert_rejected(html, "区分は背景・目的・やったこと")

    def test_025_opening_note_is_required(self) -> None:
        self.assert_rejected(make_report().replace('<p id="opening-note">', '<p id="not-opening-note">'), "一行注記")

    def test_026_opening_note_needs_pr_state(self) -> None:
        self.assert_rejected(make_report(note="対象外: Issue #156。未実施: ブラウザー表示。"), "未マージPR")

    def test_027_opening_note_needs_exclusions(self) -> None:
        self.assert_rejected(make_report(note=f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: 補足情報に記載。未実施: ブラウザー表示。'), "補足情報への誘導だけ")

    def test_028_opening_note_needs_unperformed_state(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: Issue #156の保存ルール。'
        self.assert_rejected(make_report(note=note), "対象外と未実施")

    def test_029_opening_note_must_not_defer_details(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: 補足情報に記載。未実施: 補足情報に記載。'
        self.assert_rejected(make_report(note=note), "補足情報への誘導だけ")

    def test_030_opening_note_requires_linked_pr_number(self) -> None:
        self.assert_rejected(make_report(note="関連PR: PR #257は未マージ。対象外: 保存。未実施: 表示。"), "未マージPR番号をPRへのリンク")

    def test_031_opening_character_limit(self) -> None:
        self.assert_rejected(make_report(background="人が結果を短時間で確かめられる必要がある。" + "あ" * 1250 + "。"), "1200字以内")

    def test_032_work_items_limit(self) -> None:
        items = "".join(f'<li class="work-item">変更{n}。 <a href="#evidence-1">[証跡1]</a></li>' for n in range(8))
        self.assert_rejected(make_report(work_items=items), "やったことは7項目以内")

    def test_033_completion_items_limit(self) -> None:
        items = "".join(f'<li class="completion-item" data-proof-kind="tests-ci">結果{n}。 <a href="#evidence-2">[証跡2]</a></li>' for n in range(8))
        self.assert_rejected(make_report(completion_items=items), "完了の根拠は7項目以内")

    def test_034_work_list_must_not_be_empty(self) -> None:
        self.assert_rejected(make_report(work_items=""), "変更領域がない")

    def test_035_completion_list_must_not_be_empty(self) -> None:
        self.assert_rejected(make_report(completion_items=""), "検証実績がない")

    def test_036_work_items_need_plain_description(self) -> None:
        item = '<li class="work-item"><a href="#evidence-1">[証跡1]</a></li>'
        self.assert_rejected(make_report(work_items=item), "本文で書く")

    def test_037_work_item_requires_one_evidence_link(self) -> None:
        item = '<li class="work-item">ひな形を直した。 <a href="#evidence-1">[証跡1]</a> <a href="#evidence-2">[証跡2]</a></li>'
        self.assert_rejected(make_report(work_items=item), "証跡カードへの短いリンクを1つ")

    def test_038_work_item_link_must_target_card(self) -> None:
        item = '<li class="work-item">ひな形を直した。 <a href="#missing">[証跡1]</a></li>'
        self.assert_rejected(make_report(work_items=item), "証跡カードではない")

    def test_039_work_item_link_text_is_fixed_short_form(self) -> None:
        item = '<li class="work-item">ひな形を直した。 <a href="#evidence-1">詳細</a></li>'
        self.assert_rejected(make_report(work_items=item), "リンク文字は")

    def test_040_work_item_link_must_be_last(self) -> None:
        item = '<li class="work-item">ひな形を直した。 <a href="#evidence-1">[証跡1]</a> 補足を続けた。</li>'
        self.assert_rejected(make_report(work_items=item), "文末に置く")

    def test_041_completion_item_requires_proof_kind(self) -> None:
        item = '<li class="completion-item">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>'
        self.assert_rejected(make_report(completion_items=item), "完了の根拠に検証の種類")

    def test_042_completion_item_links_must_match_cards(self) -> None:
        item = '<li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-1">[証跡1]</a></li>'
        self.assert_rejected(make_report(completion_items=item), "完了の根拠と証跡カードの数・順序")

    def test_043_parallel_work_and_proof_lists_are_rejected(self) -> None:
        work = ''.join(f'<li class="work-item">変更{n}。 <a href="#evidence-{n}">[証跡{n}]</a></li>' for n in (1, 2))
        proofs = ''.join(f'<li class="completion-item" data-proof-kind="tests-ci">結果{n}。 <a href="#evidence-{n}">[証跡{n}]</a></li>' for n in (1, 2))
        cards = card(1, "tests-ci") + card(2, "tests-ci")
        self.assert_rejected(make_report(work_items=work, completion_items=proofs, cards=cards), "同じ順番・件数")

    def test_044_proof_kind_must_match_card(self) -> None:
        html = make_report().replace('<h3 id="evidence-2" data-proof-kind="tests-ci">', '<h3 id="evidence-2" data-proof-kind="other">')
        self.assert_rejected(html, "検証種類が違う")

    def test_045_evidence_card_needs_heading_id(self) -> None:
        html = make_report().replace('<h3 id="evidence-1"', '<h3')
        self.assert_rejected(html, "idつきの見出し")

    def test_046_evidence_card_requires_three_labelled_rows(self) -> None:
        html = make_report().replace('<dt>記録</dt><dd><a href="' + COMMENT + '">Issueの記録</a></dd>', '')
        self.assert_rejected(html, "3行にする")

    def test_047_evidence_row_limit(self) -> None:
        html = make_report(cards=card(1, "other", result="あ" * 181) + card(2, "tests-ci"))
        self.assert_rejected(html, "180字以内")

    def test_048_evidence_record_rejects_relative_path(self) -> None:
        html = make_report(cards=card(1, "other", source="issue120.html") + card(2, "tests-ci"))
        self.assert_rejected(html, "一次資料の直接リンク")

    def test_049_evidence_record_rejects_nonprimary_url(self) -> None:
        html = make_report(cards=card(1, "other", source="https://example.com/result") + card(2, "tests-ci"))
        self.assert_rejected(html, "一次資料の直接リンク")

    def test_050_issue_comment_url_is_a_primary_source(self) -> None:
        errors = validate_history_file(self.history)
        self.assertEqual([], errors)

    def test_080_issue_comment_fragment_is_allowed(self) -> None:
        self.assertTrue(is_primary_source_url(COMMENT))

    def test_081_other_issue_fragment_is_rejected(self) -> None:
        self.assertFalse(is_primary_source_url(f"{ISSUE}#discussion_r123"))

    def test_082_pull_checks_url_is_allowed(self) -> None:
        self.assertTrue(is_primary_source_url(f"{PR}/checks"))

    def test_083_pull_commit_url_is_allowed(self) -> None:
        self.assertTrue(is_primary_source_url(f"{PR}/commits/75a3636c90f3149211fe7c234929417211780365"))

    def test_088_docs_blob_permalink_is_a_primary_source(self) -> None:
        sha = "75a3636c90f3149211fe7c234929417211780365"
        self.assertTrue(is_primary_source_url(f"{ROOT}/blob/{sha}/docs/issue-history/120-po-confirmation-html.md"))
        self.assertTrue(is_primary_source_url(f"{ROOT}/blob/{sha}/docs/issue-history/120-po-confirmation.md#L12-L18"))

    def test_089_blob_permalink_requires_full_sha_but_allows_repository_paths(self) -> None:
        sha = "75a3636c90f3149211fe7c234929417211780365"
        self.assertFalse(is_primary_source_url(f"{ROOT}/blob/75a3636/docs/issue-history/120-po-confirmation-html.md"))
        self.assertTrue(is_primary_source_url(f"{ROOT}/blob/{sha}/.agents/skills/po-confirmation-html/SKILL.md"))
        self.assertTrue(is_primary_source_url(f"{ROOT}/blob/{sha}/scripts/validate_template.py"))
        self.assertFalse(is_primary_source_url(f"{ROOT}/blob/{sha}"))

    def test_084_visual_requirement_needs_true_flag(self) -> None:
        errors, _ = validate_structure(make_report(), {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("data-visual-changeをtrue" in error for error in errors), errors)

    def test_085_visual_requirement_passes_with_embedded_comparison(self) -> None:
        comparison = '''<figure data-visual-comparison="true"><img src="data:image/png;base64,aGVsbG8=" alt="変更前と変更後"><figcaption>変更前と変更後</figcaption></figure>'''
        html = make_report(
            visual_change="true",
            completion_items='<li class="completion-item" data-proof-kind="visual-comparison">画面を比較した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>',
            cards=card(1, "visual-comparison", result=comparison) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertEqual([], errors)

    def test_086_visual_requirement_needs_embedded_image(self) -> None:
        errors, _ = validate_structure(make_report(visual_change="true"), {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_087_h1_title_is_not_a_link(self) -> None:
        html = make_report().replace(
            f'<span class="formal-title">{TITLE}</span>',
            f'<a href="{ISSUE}">{TITLE}</a>',
        )
        self.assert_rejected(html, "h1はプレーンな正式タイトル")

    def test_090_visual_requirement_passes_with_single_real_screen_image(self) -> None:
        screen = '<figure data-visual-screen="true"><img src="data:image/png;base64,YQ==" alt="設定画面の実際の表示"><figcaption>設定画面の実際の表示</figcaption></figure>'
        html = make_report(
            visual_change="true",
            completion_items='<li class="completion-item" data-proof-kind="visual-screen">実画面を確認した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>',
            cards=card(1, "visual-screen", result="実際の画面を確認した。" + screen) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertEqual([], errors)

    def test_091_real_screen_evidence_requires_description(self) -> None:
        screen = '<figure data-visual-screen="true"><img src="data:image/png;base64,YQ==" alt="設定画面"><figcaption></figcaption></figure>'
        html = make_report(
            visual_change="true",
            cards=card(1, "visual-screen", result="実際の画面を確認した。" + screen) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_092_visual_evidence_is_not_inferred_from_unmarked_images(self) -> None:
        image = '<img src="data:image/png;base64,YQ==" alt="画面の表示">'
        html = make_report(
            visual_change="true",
            cards=card(1, "other", result="実際の画面を確認した。" + image) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_095_visual_screen_card_needs_visual_screen_proof_kind(self) -> None:
        screen = '<figure data-visual-screen="true"><img src="data:image/png;base64,YQ==" alt="設定画面"><figcaption>設定画面</figcaption></figure>'
        html = make_report(
            visual_change="true",
            cards=card(1, "other", result=screen) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_096_visual_screen_proof_kind_is_allowed(self) -> None:
        html = make_report(completion_items='<li class="completion-item" data-proof-kind="visual-screen">画面を確かめた。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>', cards=card(1, "visual-screen") + card(2, "tests-ci"))
        errors, _ = validate_structure(html, {"120": TITLE}, self.history)
        self.assertEqual([], errors)

    def test_097_visual_comparison_card_needs_visual_comparison_proof_kind(self) -> None:
        comparison = '<figure data-visual-comparison="true"><img src="data:image/png;base64,YQ==" alt="変更前"><img src="data:image/png;base64,Yg==" alt="変更後"><figcaption>変更前と変更後</figcaption></figure>'
        html = make_report(
            visual_change="true",
            completion_items='<li class="completion-item" data-proof-kind="other">画面を比較した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>',
            cards=card(1, "other", result=comparison) + card(2, "tests-ci"),
        )
        errors, _ = validate_structure(html, {"120": TITLE}, self.history, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_051_wrong_github_owner_is_rejected(self) -> None:
        html = make_report().replace("github.com/M0G3K0/", "github.com/MOG3KO/")
        self.assert_rejected(html, "所有者またはリポジトリ")

    def test_052_wrong_repository_is_rejected(self) -> None:
        html = make_report().replace("image-to-3d-app/issues/120", "other-repo/issues/120")
        self.assert_rejected(html, "所有者またはリポジトリ")

    def test_053_naked_issue_number_is_rejected(self) -> None:
        html = make_report().replace("人が結果を短時間で確かめられる必要がある。", "Issue #94が原因だった。人が結果を短時間で確かめられる必要がある。")
        self.assert_rejected(html, "番号に種類表示とリンク")

    def test_054_number_link_requires_issue_or_pr_label(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: <a href="{ROOT}/issues/156">Issue #156</a>。未実施: 表示。<a href="{ISSUE}">#120</a>'
        html = make_report(note=note)
        self.assert_rejected(html, "番号リンクにIssueまたはPR")

    def test_055_issue_number_text_must_match_link(self) -> None:
        html = make_report().replace('>#120</a>', '> #39</a>')
        self.assert_rejected(html, "h1末尾のIssue番号は")

    def test_056_pr_number_must_use_pull_url(self) -> None:
        html = make_report(note=f'関連PR: <a href="{ISSUE}">PR #257</a>は未マージ。対象外: 保存。未実施: 表示。')
        self.assert_rejected(html, "番号の表示とリンク先が一致しない: PR")

    def test_057_long_link_text_is_rejected(self) -> None:
        html = make_report().replace('>Issueの記録</a>', '>' + '記' * 21 + '</a>')
        self.assert_rejected(html, "通常リンクは20字以内")

    def test_058_duplicate_ids_are_rejected(self) -> None:
        html = make_report().replace('<p id="out-of-scope">', '<p id="opening-note">')
        self.assert_rejected(html, "idが重複")

    def test_059_missing_internal_target_is_rejected(self) -> None:
        html = make_report().replace('href="#evidence-1"', 'href="#missing"')
        self.assert_rejected(html, "内部リンクの参照先がない")

    def test_060_image_requires_alt(self) -> None:
        image = '<img src="data:image/png;base64,YQ==" alt="">'
        html = make_report(cards=card(1, "other").replace('</dd>', image + '</dd>', 1) + card(2, "tests-ci"))
        self.assert_rejected(html, "altがない")

    def test_061_viewport_is_required(self) -> None:
        html = make_report().replace('<meta name="viewport" content="width=device-width, initial-scale=1">', '')
        self.assert_rejected(html, "viewport meta")

    def test_062_details_are_rejected(self) -> None:
        html = make_report().replace('<p id="po-done-decision">', '<details><summary>隠す</summary><p id="po-done-decision">').replace('</p>\n<div id="pull-request-status">', '</p></details>\n<div id="pull-request-status">')
        self.assert_rejected(html, "表・隠し要素")

    def test_063_evidence_table_is_rejected(self) -> None:
        html = make_report(cards=card(1, "other").replace('<dl>', '<table><tr><td>').replace('</dl>', '</td></tr></table>') + card(2, "tests-ci"))
        self.assert_rejected(html, "表・隠し要素")

    def test_064_visual_change_requires_embedded_evidence_image(self) -> None:
        self.assert_rejected(make_report(visual_change="true"), "証拠画像")

    def test_065_embedded_comparison_passes(self) -> None:
        figure = '<figure data-visual-comparison="true"><img src="data:image/png;base64,YQ==" alt="変更前"><img src="data:image/png;base64,Yg==" alt="変更後"><figcaption>変更前と変更後の比較</figcaption></figure>'
        html = make_report(visual_change="true", completion_items='<li class="completion-item" data-proof-kind="visual-comparison">画面を比較した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>', cards=card(1, "visual-comparison").replace("変更点を確認した。", "変更点を確認した。" + figure) + card(2, "tests-ci"))
        self.assertEqual([], self.inspect(html))

    def test_066_feedback_section_is_required(self) -> None:
        html = make_report().replace('id="feedback-findings"', 'id="feedback"')
        self.assert_rejected(html, "指摘を記録する欄")

    def test_067_feedback_ai_rejection_is_not_allowed(self) -> None:
        feedback = f'<ul id="feedback-findings" data-findings="present"><li class="feedback-finding" data-po-decision="rejected_by_ai">指摘を却下した。 <a href="{COMMENT}">[指摘]</a></li></ul>'
        html = make_report(feedback=feedback)
        self.assert_rejected(html, "POの判断状態")

    def test_068_feedback_needs_primary_source(self) -> None:
        feedback = '<ul id="feedback-findings" data-findings="present"><li class="feedback-finding" data-po-decision="pending">初見で指摘があった。 <a href="relative.md">[指摘]</a></li></ul>'
        self.assert_rejected(make_report(feedback=feedback), "一次資料の直接リンク")

    def test_069_feedback_none_requires_explicit_text(self) -> None:
        html = make_report().replace("<li>指摘なし</li>", "<li>特記事項はない</li>")
        self.assert_rejected(html, "指摘なし")

    def test_070_banned_internal_term_is_rejected(self) -> None:
        self.assert_rejected(make_report().replace("ひな形の区分を固定した。", "接続モックを実施した。"), "内輪の言葉")

    def test_071_banned_omission_is_rejected(self) -> None:
        self.assert_rejected(make_report().replace("ひな形の区分を固定した。", "変更などを行った。"), "内輪の言葉")

    def test_072_banned_reference_word_is_rejected(self) -> None:
        self.assert_rejected(make_report().replace("人が結果を", "上記の人が結果を"), "離れた箇所")

    def test_094_h1_number_suffix_matches_fixed_sample(self) -> None:
        html = make_report().replace('>#120</a>', '>Issue #120</a>')
        self.assert_rejected(html, "h1末尾のIssue番号は（#120）")

    def test_093_compound_with等_is_not_a_banned_standalone_word(self) -> None:
        html = make_report().replace("ひな形の区分を固定した。", "ひな形の区分を同等の条件で固定した。")
        self.assertEqual([], self.inspect(html))

    def test_073_polite_style_is_rejected(self) -> None:
        self.assert_rejected(make_report().replace("ひな形の区分を固定した。", "ひな形の区分を固定しました。"), "文体は")

    def test_074_sentence_final_da_is_rejected(self) -> None:
        self.assert_rejected(make_report().replace("ひな形の区分を固定した。", "ひな形の区分を固定したんだ。"), "文体は")

    def test_107_past_verb_ending_in_nda_is_allowed(self) -> None:
        html = make_report().replace("ひな形の区分を固定した。", "画面証拠を埋め込んだ。")
        self.assertEqual([], self.inspect(html))

    def test_075_ai_done_recommendation_is_rejected(self) -> None:
        html = make_report().replace("PO判断: このIssueをDoneにするか", "Codexの提案: Doneにできる")
        self.assert_rejected(html, "AIによるDone可否")

    def test_076_no_action_box_when_only_standard_done_decision(self) -> None:
        html = make_report().replace('<p id="po-done-decision">', '<p id="actions">').replace('id="po-done-decision"', 'id="po-done-decision"')
        self.assert_rejected(html, "標準のDone判断だけなら行動欄")

    def test_077_history_old_issue_can_be_a_predecessor(self) -> None:
        self.history.write_text(valid_history().replace("coverage_start: issue-39", "coverage_start: issue-39"), encoding="utf-8")
        self.assertEqual([], validate_history_file(self.history, {"120"}))

    def test_078_multiline_opening_in_title_order_is_preserved(self) -> None:
        self.assertEqual([], self.inspect(make_report()))

    def test_079_template_first_evidence_heading_has_proof_kind(self) -> None:
        template = Path(__file__).resolve().parents[1] / "assets" / "confirmation.html"
        source = template.read_text(encoding="utf-8")
        self.assertIn(
            '<h3 id="evidence-1" data-proof-kind="{{verification_kind}}">',
            source,
        )
        self.assertIn(
            '<span class="formal-title">{{issue_1_official_title}}</span>（<a class="issue-number" href="{{canonical_issue_url_1}}">#{{issue_number_1}}</a>）',
            source,
        )
        self.assertNotIn('<span class="muted">（<a class="issue-number"', source)
        self.assertNotIn('class="issue-title"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
