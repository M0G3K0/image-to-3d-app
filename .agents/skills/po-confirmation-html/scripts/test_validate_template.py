#!/usr/bin/env python3
"""Regression tests for the fixed-form completion HTML checker."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from validate_template import (
    count_issue_completion_conditions,
    has_dod_evidence_pointer,
    is_primary_source_url,
    validate_structure,
)


TITLE = "確認HTMLの作り方"
ROOT = "https://github.com/M0G3K0/image-to-3d-app"
ISSUE = f"{ROOT}/issues/120"
COMMENT = f"{ISSUE}#issuecomment-7345378076"
COMMENT2 = f"{ISSUE}#issuecomment-7345378077"
PR = f"{ROOT}/pull/257"
ISSUE_BODY = """## 現在の確定事項

- 確定した完了条件:
  1. 条件一。
  2. 条件二。

- 対象外: 別の条件。
"""


def dod_table(
    rows: str | None = None,
    issue_number: str = "120",
) -> str:
    if rows is None:
        rows = f'''<tr>
  <td class="dod-condition">条件一。</td>
  <td class="dod-status">満たした</td>
  <td class="dod-evidence"><a href="{PR}">PR #257</a></td>
</tr>
<tr>
  <td class="dod-condition">条件二。</td>
  <td class="dod-status">未確認</td>
  <td class="dod-evidence">scripts/test_validate_template.py</td>
</tr>'''
    return f'''<table class="dod-coverage" data-issue-number="{issue_number}">
<thead><tr><th scope="col">完了条件</th><th scope="col">判定</th><th scope="col">根拠</th></tr></thead>
<tbody>{rows}</tbody>
</table>'''


def check_structure(source: str, titles: dict[str, str] | None = None, **kwargs):
    kwargs.setdefault("issue_dod_counts", {"120": 2})
    return validate_structure(source, titles, **kwargs)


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
<section id="requirement-coverage"><h3>対象Issueの要件と扱い</h3>{dod_table()}<ul><li><a href="{ISSUE}">Issue #120の要件</a>: 記録から作る。扱いと理由: 対応した。</li></ul></section>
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
    def inspect(self, html: str, title: str | None = TITLE) -> list[str]:
        titles = {"120": title} if title is not None else None
        errors, _warnings = check_structure(html, titles)
        return errors

    def inspect_result(self, html: str, title: str | None = TITLE) -> tuple[list[str], list[str]]:
        titles = {"120": title} if title is not None else None
        return check_structure(html, titles)

    def assert_rejected(self, html: str, expected: str | None = None) -> None:
        errors = self.inspect(html)
        self.assertTrue(errors, "report unexpectedly passed")
        if expected:
            self.assertTrue(any(expected in error for error in errors), errors)

    def test_001_valid_fixed_form_passes(self) -> None:
        self.assertEqual([], self.inspect(make_report()))

    def test_dod_rows_match_current_issue_completion_conditions(self) -> None:
        body_with_old_conditions = """## 現在の確定事項

- 確定した完了条件:
  1. 現在の条件一。
  2. 現在の条件二。

## 当時の記載。現在は適用しない

### 完了条件
1. 古い条件一。
2. 古い条件二。
3. 古い条件三。
"""
        self.assertEqual(2, count_issue_completion_conditions(body_with_old_conditions))

    def test_dod_table_missing_a_row_is_rejected(self) -> None:
        one_row = '''<tr><td class="dod-condition">条件一。</td>
<td class="dod-status">満たした</td><td class="dod-evidence">docs/project-workflow.md</td></tr>'''
        html = make_report().replace(dod_table(), dod_table(rows=one_row))
        self.assert_rejected(html, "完了条件数とDoD照合表の行数が一致しない")

    def test_dod_table_is_required(self) -> None:
        html = make_report().replace(dod_table(), "")
        self.assert_rejected(html, "DoD照合表がない")

    def test_dod_table_must_not_be_empty(self) -> None:
        html = make_report().replace(dod_table(), dod_table(rows=""))
        self.assert_rejected(html, "DoD照合表が空")

    def test_dod_decision_must_be_present(self) -> None:
        html = make_report().replace('<td class="dod-status">満たした</td>', '<td class="dod-status"></td>')
        self.assert_rejected(html, "判定が空")

    def test_dod_decision_must_use_an_allowed_value(self) -> None:
        html = make_report().replace('<td class="dod-status">満たした</td>', '<td class="dod-status">Done</td>')
        self.assert_rejected(html, "判定は満たした・未達・未確認")

    def test_dod_evidence_pointer_must_be_present(self) -> None:
        html = make_report().replace(
            f'<td class="dod-evidence"><a href="{PR}">PR #257</a></td>',
            '<td class="dod-evidence">確認した</td>',
        )
        self.assert_rejected(html, "根拠にURL・リポジトリ内パス・Issue/PR参照がない")

    def test_dod_evidence_accepts_issue_reference_followed_by_japanese_text(self) -> None:
        self.assertTrue(has_dod_evidence_pointer("Issue #288への記録", []))

    def test_dod_table_accepts_unmet_and_unconfirmed_without_judging_truth(self) -> None:
        rows = f'''<tr><td class="dod-condition">条件一。</td>
<td class="dod-status">未達</td><td class="dod-evidence"><a href="{ISSUE}">Issue #120</a></td></tr>
<tr><td class="dod-condition">条件二。</td>
<td class="dod-status">未確認</td><td class="dod-evidence">docs/project-workflow.md</td></tr>'''
        html = make_report().replace(dod_table(), dod_table(rows=rows))
        self.assertEqual([], self.inspect(html))

    def test_dod_validation_requires_local_issue_body_input(self) -> None:
        errors, _ = validate_structure(make_report(), {"120": TITLE})
        self.assertTrue(any("--issue-body" in error for error in errors), errors)

    def test_cli_counts_conditions_from_local_issue_body(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.html"
            issue_body_path = Path(directory) / "issue-120.md"
            report_path.write_text(make_report(), encoding="utf-8")
            issue_body_path.write_text(ISSUE_BODY, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("validate_template.py")),
                    str(report_path),
                    "--official-title",
                    f"120={TITLE}",
                    "--issue-body",
                    f"120={issue_body_path}",
                ],
                capture_output=True,
                check=False,
                text=True,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("DoD照合表", result.stdout)

    def test_010_official_title_input_is_required(self) -> None:
        self.assertIn("--official-title", " ".join(self.inspect(make_report(), None)))

    def test_011_official_title_must_match(self) -> None:
        errors, _ = check_structure(make_report(), {"120": "別の正式タイトル"})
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
        self.assert_rejected(make_report(note="対象外: Issue #156。未実施: ブラウザー表示。"), "関連PRの状態")

    def test_opening_note_accepts_merged_pr_with_link(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>はマージ済み。対象外: 保存ルール。未実施: POレビュー。'
        html = make_report(note=note).replace("PR #257</a>は未マージ", "PR #257</a>はマージ済み")
        self.assertEqual([], self.inspect(html))

    def test_opening_note_requires_link_for_merged_pr(self) -> None:
        note = "関連PR: PR #257はマージ済み。対象外: 保存ルール。未実施: POレビュー。"
        self.assert_rejected(make_report(note=note), "関連PR番号をPRへのリンク")

    def test_027_opening_note_needs_exclusions(self) -> None:
        self.assert_rejected(make_report(note=f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: 補足情報に記載。未実施: ブラウザー表示。'), "補足情報への誘導だけ")

    def test_028_opening_note_needs_unperformed_state(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: Issue #156の保存ルール。'
        self.assert_rejected(make_report(note=note), "対象外と未実施")

    def test_029_opening_note_must_not_defer_details(self) -> None:
        note = f'関連PR: <a href="{PR}">PR #257</a>は未マージ。対象外: 補足情報に記載。未実施: 補足情報に記載。'
        self.assert_rejected(make_report(note=note), "補足情報への誘導だけ")

    def test_030_opening_note_requires_linked_pr_number(self) -> None:
        self.assert_rejected(make_report(note="関連PR: PR #257は未マージ。対象外: 保存。未実施: 表示。"), "関連PR番号をPRへのリンク")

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
        errors, _ = check_structure(make_report(), {"120": TITLE}, require_visual_change=True)
        self.assertTrue(any("data-visual-changeをtrue" in error for error in errors), errors)

    def test_085_visual_requirement_passes_with_embedded_comparison(self) -> None:
        comparison = '''<figure data-visual-comparison="true"><img src="data:image/png;base64,aGVsbG8=" alt="変更前と変更後"><figcaption>変更前と変更後</figcaption></figure>'''
        html = make_report(
            visual_change="true",
            completion_items='<li class="completion-item" data-proof-kind="visual-comparison">画面を比較した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>',
            cards=card(1, "visual-comparison", result=comparison) + card(2, "tests-ci"),
        )
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
        self.assertEqual([], errors)

    def test_086_visual_requirement_needs_embedded_image(self) -> None:
        errors, _ = check_structure(make_report(visual_change="true"), {"120": TITLE}, require_visual_change=True)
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
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
        self.assertEqual([], errors)

    def test_091_real_screen_evidence_requires_description(self) -> None:
        screen = '<figure data-visual-screen="true"><img src="data:image/png;base64,YQ==" alt="設定画面"><figcaption></figcaption></figure>'
        html = make_report(
            visual_change="true",
            cards=card(1, "visual-screen", result="実際の画面を確認した。" + screen) + card(2, "tests-ci"),
        )
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_092_visual_evidence_is_not_inferred_from_unmarked_images(self) -> None:
        image = '<img src="data:image/png;base64,YQ==" alt="画面の表示">'
        html = make_report(
            visual_change="true",
            cards=card(1, "other", result="実際の画面を確認した。" + image) + card(2, "tests-ci"),
        )
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_095_visual_screen_card_needs_visual_screen_proof_kind(self) -> None:
        screen = '<figure data-visual-screen="true"><img src="data:image/png;base64,YQ==" alt="設定画面"><figcaption>設定画面</figcaption></figure>'
        html = make_report(
            visual_change="true",
            cards=card(1, "other", result=screen) + card(2, "tests-ci"),
        )
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
        self.assertTrue(any("証拠画像" in error for error in errors), errors)

    def test_096_visual_screen_proof_kind_is_allowed(self) -> None:
        html = make_report(completion_items='<li class="completion-item" data-proof-kind="visual-screen">画面を確かめた。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>', cards=card(1, "visual-screen") + card(2, "tests-ci"))
        errors, _ = check_structure(html, {"120": TITLE})
        self.assertEqual([], errors)

    def test_097_visual_comparison_card_needs_visual_comparison_proof_kind(self) -> None:
        comparison = '<figure data-visual-comparison="true"><img src="data:image/png;base64,YQ==" alt="変更前"><img src="data:image/png;base64,Yg==" alt="変更後"><figcaption>変更前と変更後</figcaption></figure>'
        html = make_report(
            visual_change="true",
            completion_items='<li class="completion-item" data-proof-kind="other">画面を比較した。 <a href="#evidence-1">[証跡1]</a></li><li class="completion-item" data-proof-kind="tests-ci">自動検査が通った。 <a href="#evidence-2">[証跡2]</a></li>',
            cards=card(1, "other", result=comparison) + card(2, "tests-ci"),
        )
        errors, _ = check_structure(html, {"120": TITLE}, require_visual_change=True)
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

    def test_064_visual_flag_alone_does_not_require_image(self) -> None:
        self.assertEqual([], self.inspect(make_report(visual_change="true")))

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

    def test_071_each_vague_omission_is_rejected_in_authored_prose(self) -> None:
        for word in ("など", "等", "所定の", "N個"):
            with self.subTest(word=word):
                self.assert_rejected(
                    make_report().replace("ひな形の区分を固定した。", f"{word}を含む変更を行った。"),
                    "曖昧な省略表現",
                )

    def test_094_h1_number_suffix_matches_fixed_sample(self) -> None:
        html = make_report().replace('>#120</a>', '>Issue #120</a>')
        self.assert_rejected(html, "h1末尾のIssue番号は（#120）")

    def test_093_compound_with等_is_not_a_banned_standalone_word(self) -> None:
        html = make_report().replace("ひな形の区分を固定した。", "ひな形の区分を同等の条件で固定した。")
        self.assertEqual([], self.inspect(html))

    def test_107_past_verb_ending_in_nda_is_allowed(self) -> None:
        html = make_report().replace("ひな形の区分を固定した。", "画面証拠を埋め込んだ。")
        self.assertEqual([], self.inspect(html))

    def test_075_ai_done_recommendation_is_rejected(self) -> None:
        html = make_report().replace("PO判断: このIssueをDoneにするか", "Codexの提案: Doneにできる")
        self.assert_rejected(html, "AIによるDone可否")

    def test_076_no_action_box_when_only_standard_done_decision(self) -> None:
        html = make_report().replace('<p id="po-done-decision">', '<p id="actions">').replace('id="po-done-decision"', 'id="po-done-decision"')
        self.assert_rejected(html, "標準のDone判断だけなら行動欄")


    def test_110_quoted_vague_terms_are_exempt(self) -> None:
        html = make_report().replace(
            '<h2>背景</h2><p>', '<h2>背景</h2><p><q>など・等・所定の・N個</q> ', 1
        ).replace(
            '<h3>初見チェックやレビューで出た指摘</h3>',
            '<h3>初見チェックやレビューで出た指摘</h3><blockquote>など・等・所定の・N個</blockquote>',
            1,
        )
        self.assertEqual([], self.inspect(html))

    def test_111_vague_terms_inside_q_use_inline_markup(self) -> None:
        html = make_report().replace('<h2>背景</h2><p>', '<h2>背景</h2><p><q>など</q> ', 1)
        self.assertEqual([], self.inspect(html))

    def test_112_blockquote_is_rejected_outside_supplemental(self) -> None:
        html = make_report().replace('<h2>背景</h2><p>', '<h2>背景</h2><blockquote>引用</blockquote><p>', 1)
        self.assert_rejected(html, '補足情報以外のblockquote')

    def test_113_template_sets_japanese_quote_marks(self) -> None:
        template = Path(__file__).resolve().parents[1] / "assets" / "confirmation.html"
        source = template.read_text(encoding="utf-8")
        self.assertRegex(source, r'q\s*\{[^}]*quotes:\s*["“]')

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
