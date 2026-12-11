"""Regression cases for the PO confirmation HTML checker."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_template  # noqa: E402


REPO = "https://github.com/M0G3K0/image-to-3d-app"
ISSUE_235 = f"{REPO}/issues/235"
ISSUE_236 = f"{REPO}/issues/236"


def make_report(
    *,
    action: bool = False,
    action_flag: bool | None = None,
    bad_internal_link: bool = False,
    bad_record_link: bool = False,
    relative_evidence_record: bool = False,
    bad_card_rows: bool = False,
    duplicate_id: bool = False,
    empty_alt: bool = False,
    wrong_section_order: bool = False,
    background_sentences: int = 2,
    missing_title: bool = False,
    title_moved_out_of_h1: bool = False,
    wrong_title_text: bool = False,
    bad_work_item: bool = False,
    missing_card: bool = False,
    hidden_content: bool = False,
    banned_word: bool = False,
    bad_style: bool = False,
    ai_done_claim: bool = False,
    bad_owner: bool = False,
    long_evidence_row: bool = False,
    missing_origin: bool = False,
    missing_requirement: bool = False,
    wrong_requirement_issue: bool = False,
    missing_pr_status: bool = False,
    missing_out_of_scope: bool = False,
    feedback_present: bool = False,
    feedback_decision: str = "pending",
    feedback_source_link: bool = True,
    nested_opening_block: bool = False,
    long_link: bool = False,
    too_many_work_items: bool = False,
    too_many_evidence_items: bool = False,
    opening_over_limit: bool = False,
    purpose_three_sentences: bool = False,
    bare_issue_number: bool = False,
    title_number_first: bool = False,
    bad_number_link: bool = False,
    missing_work_evidence_link: bool = False,
    missing_problem_reference: bool = False,
    missing_work_purpose_reference: bool = False,
    missing_evidence_work_reference: bool = False,
    bad_chain_target: bool = False,
    multiple_problems: bool = False,
    orphaned_problem: bool = False,
    mismatched_card_work_reference: bool = False,
    visual_change: bool = False,
    missing_visual_comparison: bool = False,
    implementation_phrase_in_opening: bool = False,
    completion_contains_work: bool = False,
    opening_note_mode: str | None = None,
) -> str:
    flag = action if action_flag is None else action_flag
    owner = "MOG3KO" if bad_owner else "M0G3K0"
    repo = f"https://github.com/{owner}/image-to-3d-app"
    title_url = f"{repo}/issues/235"
    source_issue_url = f"{repo}/issues/120"
    record_url = "issue120-origin-separation-check.html" if relative_evidence_record else ("" if bad_record_link else f'{repo}/issues/235')
    official_title = "docs: 確認HTMLの形と証拠を直す"
    displayed_title = "作業報告：見つけたこと" if wrong_title_text else official_title
    title = "" if missing_title else (
        '<a class="issue-title" data-issue-number="235" '
        f'href="{title_url}">{displayed_title}</a>'
    )
    number_href = f'{repo}/issues/236' if bad_number_link else title_url
    issue_number_link = f'<a class="issue-number" href="{number_href}">Issue #235</a>'
    h1_title = f'{title} <span class="muted issue-number-label">（{issue_number_link}）</span>'
    if title_number_first:
        h1_title = f'<span class="muted">（{issue_number_link}）</span> {title}'
    h1 = f'<h1 id="report-title">{h1_title}</h1>'
    if title_moved_out_of_h1:
        h1 = '<h1 id="report-title">完了確認</h1>'
    background = f'人が結果を少ない手間で判断できることが大切である。<span id="problem-1" data-chain-problem="true" data-origin-issue-number="235" data-origin-source="{title_url}">旧版は説明が長く、必要な内容を探しにくかった。 <a href="{title_url}">[Issue #235]</a></span>'
    if multiple_problems:
        background = f'人が結果を少ない手間で判断できることが大切である。<span id="problem-1" data-chain-problem="true" data-origin-issue-number="235" data-origin-source="{title_url}">旧版は説明が長く、 <a href="{title_url}">[Issue #235]</a></span><span id="problem-2" data-chain-problem="true" data-origin-issue-number="235" data-origin-source="{title_url}">必要な内容も探しにくかった。 <a href="{title_url}">[Issue #235]</a></span>'
    if background_sentences == 1:
        background = "人が結果を少ない手間で判断できることが大切である。"
    elif background_sentences == 3:
        background += "読み返す負担も増えていた。"
    if bad_style:
        background = '人が結果を少ない手間で判断できることが大切だ。<span id="problem-1" data-chain-problem="true">旧版は説明が長く、必要な内容を探しにくかった。</span>'
    if implementation_phrase_in_opening:
        background = background.replace("旧版は説明が長く", "data-purpose-refsで旧版は説明が長く")
    purpose_tail = "確認を短くする。さらに誤りを見つける。" if purpose_three_sentences else ""
    if opening_over_limit:
        purpose_tail = "あ" * (validate_template.MAX_OPENING_CHARS + 10) + "。"
    if bare_issue_number:
        purpose_tail += "参照先は #777。"
    problem_refs = "problem-404" if bad_chain_target else ("" if missing_problem_reference else ("problem-1" if orphaned_problem else "problem-1 problem-2" if multiple_problems else "problem-1"))
    origin = "" if missing_origin else (
        f'<p id="origin-issue" data-origin-state="linked">発端の'
        f'<a href="{source_issue_url}">Issue #120</a>を引き継ぎ、'
        f'<span id="purpose-1" data-chain-purpose="true" data-problem-refs="{problem_refs}">完了報告を読みやすくする。</span>{purpose_tail}</p>'
    )
    pr_status = "" if missing_pr_status else (
        f'<div id="pull-request-status"><h3>関係するPR</h3><ul id="related-prs">'
        f'<li><a href="{repo}/pull/255">PR #255</a>は未マージ。</li></ul></div>'
    )
    out_of_scope = "" if missing_out_of_scope else '<p id="out-of-scope">今回の対象外: Issueを閉じる判断。</p>'
    title_in_purpose = (
        f'<p><a class="issue-title" href="{title_url}">docs: 確認HTMLの形と証拠を直す</a></p>'
        if title_moved_out_of_h1 else ""
    )
    work_link = "" if missing_work_evidence_link else ' <a href="#evidence-1">[証跡1]</a>'
    work_item = "画面の証拠を本文に置き、根拠をすぐ読める形にした。" + work_link
    if bad_work_item:
        work_item = "画面の証拠を置いた。さらに根拠を整理した。" + work_link
    work_requirement = ""
    if not missing_requirement:
        requirement_issue = "236" if wrong_requirement_issue else "235"
        work_requirement = (
            '<li id="requirement-1" class="issue-requirement" data-issue-number="'
            f'{requirement_issue}" data-disposition="implemented" data-work-refs="work-1">'
            f'<a href="{repo}/issues/{requirement_issue}">Issue #{requirement_issue}</a>の要件: 証拠を見せる。扱いと理由: 画面の証拠をHTMLに載せた。</li>'
        )
    link = "#missing" if bad_internal_link else "#evidence-1"
    result = "通過"
    if long_evidence_row:
        result += "あ" * validate_template.MAX_EVIDENCE_ROW_CHARS
    card_id = ' id="same"' if duplicate_id else ""
    record = "記録" if bad_record_link else f'<a href="{record_url}">Issue #235の確認記録</a>'
    extra_label = '<dt>補足</dt><dd>不要な行</dd>' if bad_card_rows else ""
    image = '<img src="image.png" alt="検査画面">' if empty_alt else '<img src="image.png" alt="検査画面">'
    first_card_work_refs = "work-2" if mismatched_card_work_reference else "work-1"
    visual_markup = "" if missing_visual_comparison else (
        '<figure data-visual-comparison="true"><img src="data:image/png;base64,aGVsbG8=" alt="変更前と変更後の比較">'
        '<figcaption>変更前と変更後</figcaption></figure>'
    ) if visual_change else ""
    card = "" if missing_card else (
        f'<article class="evidence-card"{card_id}>'
        f'<h3 id="evidence-1" data-proof-kind="tests-ci" data-work-refs="{first_card_work_refs}">自動チェックがリンク切れを防ぐか</h3>'
        f'<dl><dt>やり方</dt><dd>検査器を実行した</dd>'
        f'<dt>結果</dt><dd>{result}{image}{visual_markup}</dd>'
        f'<dt>記録</dt><dd>{record}</dd>{extra_label}</dl></article>'
    )
    if mismatched_card_work_reference:
        card += (
            '<article class="evidence-card"><h3 id="evidence-2" data-proof-kind="other" data-work-refs="work-2">別の記録が正しく読めるか</h3>'
            f'<dl><dt>やり方</dt><dd>補足を確認した</dd><dt>結果</dt><dd>表示を確認した</dd>'
            f'<dt>記録</dt><dd><a href="{ISSUE_236}">Issue #236の記録</a></dd></dl></article>'
        )
    if duplicate_id and card:
        card = card.replace('<h3 id="evidence-1"', '<span id="same"></span><h3 id="evidence-1"', 1)
    action_html = (
        '<p id="actions">期限までに選択肢を選ぶ</p>'
        if action else ""
    )
    feedback = '<ul id="feedback-findings" data-findings="none"><li>指摘なし</li></ul>'
    if feedback_present:
        href = f' <a href="{ISSUE_235}">Issue #235の指摘</a>' if feedback_source_link else ""
        feedback = (
            '<ul id="feedback-findings" data-findings="present">'
            f'<li class="feedback-finding" data-po-decision="{feedback_decision}">'
            f'読み手の指摘内容と場所{href}</li></ul>'
        )
    evidence_result = "結果"
    evidence_index = '<li id="completion-1" class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1">検査結果を確かめる <a href="#evidence-1">[証跡1]</a></li>'
    if completion_contains_work:
        evidence_index = evidence_index.replace("検査結果を確かめる", "検査規則を追加したことを確かめる")
    if long_link:
        evidence_index = '<li>検査結果を確かめる <a href="#evidence-1">' + "長" * (validate_template.MAX_SHORT_LINK_CHARS + 1) + '</a></li>'
    if too_many_evidence_items:
        evidence_index = "".join(
            f'<li>検査結果{i}を確かめる <a href="#evidence-1">[証跡1]</a></li>'
            for i in range(validate_template.MAX_OPENING_ITEMS + 1)
        )
    purpose_ref = "purpose-404" if bad_chain_target else ("" if missing_work_purpose_reference else "purpose-1")
    work_items = f'<li id="work-1" class="work-item" data-purpose-refs="{purpose_ref}">{work_item}</li>'
    if mismatched_card_work_reference:
        work_items += '<li id="work-2" class="work-item" data-purpose-refs="purpose-1">補足の説明を追加して、必要な内容を明確にした。 <a href="#evidence-2">[証跡2]</a></li>'
    if too_many_work_items:
        work_items = "".join(
            f'<li id="work-{index}" class="work-item" data-purpose-refs="purpose-1">確認内容を短い文章で記録した。 <a href="#evidence-1">[証跡1]</a></li>'
            for index in range(1, validate_template.MAX_OPENING_ITEMS + 2)
        )
    work_done_html = f'<ul id="work-items">{work_items}</ul>'
    evidence_work_ref = "work-404" if bad_chain_target else ("" if missing_evidence_work_reference else "work-1")
    evidence_index = evidence_index.replace('data-work-refs="work-1"', f'data-work-refs="{evidence_work_ref}"', 1)
    if mismatched_card_work_reference:
        evidence_index += '<li id="completion-2" class="completion-item" data-proof-kind="other" data-work-refs="work-2">説明の追加を確かめる <a href="#evidence-2">[証跡2]</a></li>'
    if too_many_evidence_items:
        evidence_index = "".join(
            f'<li id="completion-{index}" class="completion-item" data-work-refs="work-1">検査結果{index}を確かめる <a href="#evidence-1">[証跡1]</a></li>'
            for index in range(1, validate_template.MAX_OPENING_ITEMS + 2)
        )
    if nested_opening_block:
        work_done_html = work_done_html.replace("</section>", "") + "<div>別ブロック</div>"
    sections = [
        ("background", "背景", f"<p>{background}</p>"),
        (
            "purpose", "目的",
            f'{origin}{title_in_purpose}',
        ),
        (
            "work-done", "やったこと",
            work_done_html,
        ),
        ("completion-evidence", "完了の根拠", f'<ul>{evidence_index if not bad_internal_link else evidence_index.replace("href=\"#evidence-1\"", "href=\"#missing\"", 1)}</ul>{action_html}'),
        ("evidence-details", "証跡", card),
        (
            "supplemental-info", "補足情報",
            '<p id="po-done-decision">PO判断: このIssueをDoneにするか</p>'
            f'{pr_status}{out_of_scope}<div id="requirement-coverage"><h3>対象Issueの要件と扱い</h3>'
            f'<ul>{work_requirement}</ul></div>{feedback}<p>依頼者・受注者・作成者の役割、確認した版、タイムライン。</p>',
        ),
    ]
    if wrong_section_order:
        sections[0], sections[1] = sections[1], sections[0]
    section_html = "".join(
        f'<section id="{identifier}"><h2>{heading}</h2>{contents}</section>'
        for identifier, heading, contents in sections
    )
    opening_note = (
        '<p id="opening-note">関連PR: <a href="' + repo + '/pull/255">PR #255</a>は未マージ。'
        '対象外: Issueを閉じる判断。未実施: 最終表示確認。'
        '<a href="#supplemental-info">補足情報</a></p>'
    )
    if opening_note_mode == "generic":
        opening_note = '<p id="opening-note">関係するPRの状態と対象外の詳細は <a href="#supplemental-info">補足情報</a>に記載。</p>'
    elif opening_note_mode == "pointer-only-details":
        opening_note = (
            '<p id="opening-note">関連PR: <a href="' + repo + '/pull/255">PR #255</a>は未マージ。'
            '対象外: 詳しくは補足情報に記載。未実施: 最終表示確認。'
            '<a href="#supplemental-info">補足情報</a></p>'
        )
    elif opening_note_mode == "missing-exclusion":
        opening_note = '<p id="opening-note">関連PR: <a href="' + repo + '/pull/255">PR #255</a>は未マージ。未実施: 最終表示確認。<a href="#supplemental-info">補足情報</a></p>'
    elif opening_note_mode == "missing-unperformed":
        opening_note = '<p id="opening-note">関連PR: <a href="' + repo + '/pull/255">PR #255</a>は未マージ。対象外: Issueを閉じる判断。<a href="#supplemental-info">補足情報</a></p>'
    elif opening_note_mode == "missing-pr":
        opening_note = '<p id="opening-note">関連PR: PRなし。対象外: Issueを閉じる判断。未実施: なし。<a href="#supplemental-info">補足情報</a></p>'
    section_html = section_html.replace(
        '<section id="evidence-details">', opening_note + '<section id="evidence-details">'
    )
    hidden = "<details><summary>補足</summary>隠れた情報</details>" if hidden_content else ""
    banned = "確認したなどの記述" if banned_word else ""
    claim = "Codexの見立てはDoneにできる。" if ai_done_claim else ""
    return (
        '<!doctype html><html lang="ja"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        f'<body data-report-kind="completion" data-action-needed="{str(flag).lower()}" data-visual-change="{str(visual_change).lower()}">'
        f'<header>{h1}</header><main>{section_html}{hidden}{banned}{claim}</main></body></html>'
    )


def make_keyed_regression_report(
    *,
    missing_stage: str | None = None,
    wrong_stage_key: str | None = None,
    missing_test_refs: str | None = None,
    second_problem: bool = False,
    duplicate_problem_key: bool = False,
) -> str:
    source = make_report()
    source = source.replace(
        'data-chain-problem="true"',
        'data-chain-problem="true" data-regression-key="owner-url"',
        1,
    )
    source = source.replace(
        'data-chain-purpose="true"',
        'data-chain-purpose="true" data-regression-key="owner-url"',
        1,
    )
    source = source.replace(
        'class="work-item" data-purpose-refs="purpose-1"',
        'class="work-item" data-purpose-refs="purpose-1" data-regression-key="owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    source = source.replace(
        'class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1"',
        'class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    source = source.replace(
        'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1"',
        'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    if missing_stage:
        replacements = {
            "problem": 'data-chain-problem="true" data-regression-key="owner-url"',
            "purpose": 'data-chain-purpose="true" data-regression-key="owner-url"',
            "work": 'data-purpose-refs="purpose-1" data-regression-key="owner-url"',
            "completion": 'data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url"',
            "card": 'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url"',
        }
        target = replacements[missing_stage]
        source = source.replace(target, target.replace(' data-regression-key="owner-url"', ""), 1)
    if wrong_stage_key:
        markers = {
            "problem": 'data-chain-problem="true" data-regression-key="owner-url"',
            "purpose": 'data-chain-purpose="true" data-regression-key="owner-url"',
            "work": 'data-purpose-refs="purpose-1" data-regression-key="owner-url"',
            "completion": 'data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url"',
            "card": 'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url"',
        }
        marker = markers[wrong_stage_key]
        source = source.replace(marker, marker.replace("owner-url", "title-position"), 1)
    if missing_test_refs:
        if missing_test_refs == "work":
            marker = 'data-regression-key="owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"'
            source = source.replace(marker, 'data-regression-key="owner-url"', 1)
        elif missing_test_refs == "card":
            marker = 'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"'
            source = source.replace(marker, marker.replace(' data-test-refs="test_github_owner_typo_with_letter_o_fails"', ""), 1)
    if second_problem:
        source = source.replace(
            '</span></p></section>',
            '<span id="problem-2" data-chain-problem="true" data-regression-key="formal-title">別の不備がある。</span></p></section>',
            1,
        )
        source = source.replace('data-problem-refs="problem-1"', 'data-problem-refs="problem-1 problem-2"', 1)
    if duplicate_problem_key:
        source = source.replace(
            '</span></p></section>',
            '<span id="problem-2" data-chain-problem="true" data-regression-key="owner-url">同じ不備が重複している。</span></p></section>',
            1,
        )
    return source


def make_rework_regression_report() -> str:
    source = make_report()
    source = source.replace(
        'data-chain-purpose="true" data-problem-refs="problem-1"',
        'data-chain-purpose="true" data-problem-refs="problem-1" data-rework-finding-refs="rework-finding-1" data-regression-key="later-owner-url"',
        1,
    )
    source = source.replace(
        'class="work-item" data-purpose-refs="purpose-1"',
        'class="work-item" data-purpose-refs="purpose-1" data-regression-key="later-owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    source = source.replace(
        'class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1"',
        'class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="later-owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    source = source.replace(
        'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1"',
        'id="evidence-1" data-proof-kind="tests-ci" data-work-refs="work-1" data-regression-key="later-owner-url" data-test-refs="test_github_owner_typo_with_letter_o_fails"',
        1,
    )
    rework_finding = (
        '<div id="revision-findings"><h3>今回の改訂につながった指摘</h3><ul>'
        '<li id="rework-finding-1" data-rework-finding="true" data-regression-key="later-owner-url">'
        f'後の検品で見つかった誤り <a href="{ISSUE_235}">Issue #235の指摘</a></li></ul></div>'
    )
    return source.replace('<ul id="feedback-findings"', rework_finding + '<ul id="feedback-findings"', 1)


class ValidateTemplateRegressionTests(unittest.TestCase):
    def assert_valid(self, source: str, official_title: str = "docs: 確認HTMLの形と証拠を直す") -> None:
        errors, _ = validate_template.validate_structure(
            source,
            expected_issue_titles={"235": official_title},
            expected_origin_sources={"235": f"{REPO}/issues/235"},
        )
        self.assertEqual([], errors)

    def assert_invalid_with(self, source: str, expected: str) -> None:
        errors, _ = validate_template.validate_structure(
            source,
            expected_issue_titles={"235": "docs: 確認HTMLの形と証拠を直す"},
            expected_origin_sources={"235": f"{REPO}/issues/235"},
        )
        self.assertTrue(any(expected in error for error in errors), errors)

    def test_complete_report_passes(self) -> None:
        self.assert_valid(make_report())

    def test_conditional_action_is_allowed_inside_completion_evidence(self) -> None:
        self.assert_valid(make_report(action=True))

    def test_standard_done_only_report_rejects_action_field(self) -> None:
        self.assert_invalid_with(make_report(action=True, action_flag=False), "標準のDone判断だけ")

    def test_special_action_requires_action_field(self) -> None:
        self.assert_invalid_with(make_report(action=False, action_flag=True), "特別なPOの行動")

    def test_opening_sections_must_be_in_order(self) -> None:
        self.assert_invalid_with(make_report(wrong_section_order=True), "4区分が")

    def test_question_led_opening_cannot_replace_the_four_fixed_sections(self) -> None:
        source = make_report()
        source = re.sub(
            r'<section id="background">.*?<section id="evidence-details">',
            '<section id="question-led"><h2>冒頭で確認する3点</h2><p>3問への回答</p></section>'
            '<section id="evidence-details">',
            source,
            count=1,
            flags=re.DOTALL,
        )
        self.assert_invalid_with(source, "区分が必須の6つと一致しない")

    def test_background_must_have_two_sentences(self) -> None:
        self.assert_invalid_with(make_report(background_sentences=1), "背景は")
        self.assert_invalid_with(make_report(background_sentences=3), "背景は")

    def test_issue_titles_must_be_in_the_h1(self) -> None:
        self.assert_invalid_with(make_report(title_moved_out_of_h1=True), "正式タイトル")

    def test_h1_title_must_match_the_primary_source_title(self) -> None:
        self.assert_invalid_with(
            make_report(wrong_title_text=True),
            "一次資料の正式タイトルと一致しない",
        )

    def test_primary_source_title_is_required_for_completion_reports(self) -> None:
        errors, _ = validate_template.validate_structure(make_report())
        self.assertTrue(any("--official-title" in error for error in errors), errors)

    def test_cli_requires_primary_title_and_reports_checked_file_hash(self) -> None:
        source = make_report()
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.html"
            report_path.write_text(source, encoding="utf-8")
            script_path = Path(__file__).resolve().with_name("validate_template.py")
            missing_title = subprocess.run(
                [sys.executable, str(script_path), str(report_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(0, missing_title.returncode)
            self.assertIn("--official-title", missing_title.stderr)
            self.assertIn("--origin-source", missing_title.stderr)

            result = subprocess.run(
                [
                    sys.executable,
                    str(script_path),
                    str(report_path),
                    "--official-title",
                    "235=docs: 確認HTMLの形と証拠を直す",
                    "--origin-source",
                    f"235={REPO}/issues/235",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn(hashlib.sha256(source.encode("utf-8")).hexdigest(), result.stdout)

    def test_missing_formal_issue_title_fails(self) -> None:
        self.assert_invalid_with(make_report(missing_title=True), "正式タイトル")

    def test_github_owner_typo_with_letter_o_fails(self) -> None:
        self.assert_invalid_with(make_report(bad_owner=True), "正しい所有者・リポジトリ")

    def test_work_items_must_be_one_short_sentence(self) -> None:
        self.assert_invalid_with(make_report(bad_work_item=True), "1文で書く")

    def test_origin_issue_must_be_linked(self) -> None:
        self.assert_invalid_with(make_report(missing_origin=True), "発端Issue")

    def test_each_target_issue_needs_requirement_rows(self) -> None:
        self.assert_invalid_with(make_report(missing_requirement=True), "対象Issueの要件と扱いを一件ずつ")

    def test_requirement_source_must_link_to_the_issue_named_by_the_row(self) -> None:
        source = make_report().replace(
            f'<a href="{ISSUE_235}">Issue #235</a>の要件:',
            f'<a href="{ISSUE_236}">Issue #235</a>の要件:',
            1,
        )
        self.assert_invalid_with(source, "同じIssue本文またはそのコメント")

    def test_primary_source_urls_must_be_direct_records(self) -> None:
        for url in [
            ISSUE_235,
            ISSUE_235 + "#issuecomment-123456",
            f"{REPO}/pull/257",
            f"{REPO}/commit/1234567",
            f"{REPO}/actions/runs/123456",
        ]:
            with self.subTest(url=url):
                self.assertTrue(validate_template.is_primary_source_url(url))
        for url in [
            "issue120-origin-separation-check.html",
            REPO,
            f"{REPO}/tree/main/docs",
            f"https://github.com/M0G3K0/image-to-3d-app/issues/not-a-number",
            "https://github.com.evil/M0G3K0/image-to-3d-app/issues/235",
        ]:
            with self.subTest(url=url):
                self.assertFalse(validate_template.is_primary_source_url(url))

    def test_requirement_issue_numbers_must_match_h1_targets(self) -> None:
        self.assert_invalid_with(make_report(wrong_requirement_issue=True), "h1の対象Issueすべて")

    def test_pr_state_is_required(self) -> None:
        self.assert_invalid_with(make_report(missing_pr_status=True), "PRのマージ状態")

    def test_out_of_scope_is_required(self) -> None:
        self.assert_invalid_with(make_report(missing_out_of_scope=True), "今回の対象外")

    def test_evidence_index_and_cards_must_match(self) -> None:
        self.assert_invalid_with(make_report(missing_card=True), "1対1で対応")

    def test_long_evidence_row_fails(self) -> None:
        self.assert_invalid_with(make_report(long_evidence_row=True), "行が180字")

    def test_relative_local_evidence_record_link_fails(self) -> None:
        self.assert_invalid_with(make_report(relative_evidence_record=True), "一次資料の絶対URL")

    def test_visual_change_requires_embedded_before_after_comparison(self) -> None:
        self.assert_valid(make_report(visual_change=True))
        self.assert_invalid_with(
            make_report(visual_change=True, missing_visual_comparison=True),
            "変更前後の画像をHTMLへ埋め込んだ比較",
        )

    def test_opening_note_cannot_replace_direct_facts_with_a_supplemental_link(self) -> None:
        self.assert_invalid_with(make_report(opening_note_mode="generic"), "未マージPRの番号と状態")
        self.assert_invalid_with(
            make_report(opening_note_mode="pointer-only-details"),
            "補足情報への誘導だけにしない",
        )

    def test_opening_note_names_exclusions_and_unperformed_checks(self) -> None:
        self.assert_invalid_with(make_report(opening_note_mode="missing-exclusion"), "主な対象外項目")
        self.assert_invalid_with(make_report(opening_note_mode="missing-unperformed"), "未実施項目")
        self.assert_valid(make_report(opening_note_mode="missing-pr"))

    def test_opening_does_not_expose_internal_html_attributes(self) -> None:
        self.assert_invalid_with(make_report(implementation_phrase_in_opening=True), "内部実装の説明")

    def test_completion_evidence_cannot_describe_work_added(self) -> None:
        self.assert_invalid_with(make_report(completion_contains_work=True), "変更作業でなく")

    def test_multiple_evidence_cards_match_in_order(self) -> None:
        source = make_report()
        source = source.replace(
            '<li id="completion-1" class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1">検査結果を確かめる <a href="#evidence-1">[証跡1]</a></li>',
            '<li id="completion-1" class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1">検査結果を確かめる <a href="#evidence-1">[証跡1]</a></li>'
            '<li id="completion-2" class="completion-item" data-proof-kind="other" data-work-refs="work-1">画面の変化を確かめる <a href="#evidence-2">[証跡2]</a></li>',
        )
        second = (
            '<article class="evidence-card"><h3 id="evidence-2" data-proof-kind="other" data-work-refs="work-1">画面の変化が分かるか</h3>'
            '<dl><dt>やり方</dt><dd>変更前後を比べた</dd><dt>結果</dt><dd>差を確認した</dd>'
            f'<dt>記録</dt><dd><a href="{ISSUE_236}">Issue #236の記録</a></dd></dl></article>'
        )
        source = source.replace('</section><section id="supplemental-info">', second + '</section><section id="supplemental-info">')
        self.assert_valid(source)

    def test_work_item_must_link_to_evidence(self) -> None:
        self.assert_invalid_with(make_report(missing_work_evidence_link=True), "やったことの各項目")

    def test_background_problem_must_connect_to_purpose(self) -> None:
        self.assert_invalid_with(make_report(missing_problem_reference=True), "各目的から背景の具体的な困りごと")

    def test_background_problem_must_link_its_origin_record(self) -> None:
        source = make_report().replace(' data-origin-source="https://github.com/M0G3K0/image-to-3d-app/issues/235"', "", 1)
        self.assert_invalid_with(source, "背景の困りごとに起点の一次資料リンク")

    def test_background_origin_metadata_must_match_its_visible_link(self) -> None:
        source = make_report().replace(
            'data-origin-source="https://github.com/M0G3K0/image-to-3d-app/issues/235"',
            'data-origin-source="https://github.com/M0G3K0/image-to-3d-app/issues/94"',
            1,
        )
        self.assert_invalid_with(source, "背景の困りごとに起点の一次資料リンク")

    def test_origin_source_must_be_supplied_by_the_checker_operator(self) -> None:
        errors, _ = validate_template.validate_structure(
            make_report(),
            expected_issue_titles={"235": "docs: 確認HTMLの形と証拠を直す"},
        )
        self.assertTrue(any("--origin-source" in error for error in errors), errors)

    def test_work_item_must_connect_to_purpose(self) -> None:
        self.assert_invalid_with(make_report(missing_work_purpose_reference=True), "やったことの各項目から目的への参照")

    def test_completion_evidence_must_connect_to_work_item(self) -> None:
        self.assert_invalid_with(make_report(missing_evidence_work_reference=True), "完了の根拠の各項目から")

    def test_one_verification_card_can_cover_multiple_change_areas(self) -> None:
        source = make_report()
        work_two = '<li id="work-2" class="work-item" data-purpose-refs="purpose-1">画面の比較画像を添え、見た目の変化を確かめられる形にした。 <a href="#evidence-1">[証跡1]</a></li>'
        source = source.replace('</ul></section><section id="completion-evidence">', work_two + '</ul></section><section id="completion-evidence">', 1)
        source = source.replace('data-work-refs="work-1"', 'data-work-refs="work-1 work-2"')
        self.assert_valid(source)

    def test_change_areas_and_verification_types_are_not_parallel_lists(self) -> None:
        source = make_report()
        work_two = '<li id="work-2" class="work-item" data-purpose-refs="purpose-1">画面の比較画像を添え、見た目の変化を確かめられる形にした。 <a href="#evidence-2">[証跡2]</a></li>'
        source = source.replace('</ul></section><section id="completion-evidence">', work_two + '</ul></section><section id="completion-evidence">', 1)
        source = source.replace(
            '<li id="completion-1" class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1">検査結果を確かめる <a href="#evidence-1">[証跡1]</a></li>',
            '<li id="completion-1" class="completion-item" data-proof-kind="tests-ci" data-work-refs="work-1">検査結果を確かめる <a href="#evidence-1">[証跡1]</a></li>'
            '<li id="completion-2" class="completion-item" data-proof-kind="other" data-work-refs="work-2">画面の変化を確かめる <a href="#evidence-2">[証跡2]</a></li>',
            1,
        )
        source = source.replace('data-work-refs="work-1">Issue #235の要件:', 'data-work-refs="work-1 work-2">Issue #235の要件:', 1)
        card_two = (
            '<article class="evidence-card"><h3 id="evidence-2" data-proof-kind="other" data-work-refs="work-2">画面の変化が分かるか</h3>'
            '<dl><dt>やり方</dt><dd>変更前後を比べた</dd><dt>結果</dt><dd>差を確認した</dd>'
            f'<dt>記録</dt><dd><a href="{ISSUE_236}">Issue #236の記録</a></dd></dl></article>'
        )
        source = source.replace('</section><section id="supplemental-info">', card_two + '</section><section id="supplemental-info">', 1)
        self.assert_invalid_with(source, "同じ順番・件数の証跡一覧にしない")

    def test_work_and_evidence_links_must_describe_the_same_work(self) -> None:
        self.assert_invalid_with(
            make_report(mismatched_card_work_reference=True),
            "やったことのリンク先カードに、その作業の記録があること",
        )

    def test_chain_reference_must_point_to_an_existing_node(self) -> None:
        self.assert_invalid_with(make_report(bad_chain_target=True), "参照を正しく置く")

    def test_distinct_background_problems_can_share_a_purpose(self) -> None:
        self.assert_valid(make_report(multiple_problems=True))

    def test_every_distinct_background_problem_needs_a_purpose_reference(self) -> None:
        self.assert_invalid_with(
            make_report(multiple_problems=True, orphaned_problem=True),
            "背景の具体的な困りごとが目的に結びついていない",
        )

    def test_regression_failure_has_one_trace_through_test_and_evidence(self) -> None:
        self.assert_valid(make_keyed_regression_report())

    def test_regression_trace_cannot_omit_a_stage(self) -> None:
        for stage in ["purpose", "work", "completion", "card"]:
            with self.subTest(stage=stage):
                self.assert_invalid_with(
                    make_keyed_regression_report(missing_stage=stage),
                    "不備ごとに出典・目的・変更・検証結果・証跡カードを同じキー",
                )

    def test_regression_trace_cannot_change_failure_key_midway(self) -> None:
        for stage in ["purpose", "work", "completion", "card"]:
            with self.subTest(stage=stage):
                self.assert_invalid_with(
                    make_keyed_regression_report(wrong_stage_key=stage),
                    "不備ごとに出典・目的・変更・検証結果・証跡カードを同じキー",
                )

    def test_regression_work_and_evidence_must_name_tests(self) -> None:
        self.assert_invalid_with(
            make_keyed_regression_report(missing_test_refs="work"),
            "変更に自動テスト名を記す",
        )
        self.assert_invalid_with(
            make_keyed_regression_report(missing_test_refs="card"),
            "不備の証跡カードに対応する変更と同じ自動テスト名",
        )

    def test_regression_test_names_must_match_across_evidence(self) -> None:
        source = make_keyed_regression_report().replace(
            'data-test-refs="test_github_owner_typo_with_letter_o_fails"',
            'data-test-refs="test_issue_titles_must_be_in_the_h1"',
            1,
        )
        self.assert_invalid_with(source, "不備の検証結果に対応する変更と同じ自動テスト名")

    def test_regression_failures_cannot_share_a_purpose(self) -> None:
        self.assert_invalid_with(
            make_keyed_regression_report(second_problem=True),
            "起点の不備の目的は同じキーを持つ背景の一件だけ",
        )

    def test_regression_problem_key_must_be_unique(self) -> None:
        self.assert_invalid_with(
            make_keyed_regression_report(duplicate_problem_key=True),
            "同じ不備キーの出典は一件",
        )

    def test_later_rework_finding_is_traced_without_becoming_background(self) -> None:
        self.assert_valid(make_rework_regression_report())

    def test_rework_purpose_must_reference_the_supplemental_finding(self) -> None:
        source = make_rework_regression_report().replace(
            'data-rework-finding-refs="rework-finding-1"',
            'data-rework-finding-refs="rework-finding-404"',
            1,
        )
        self.assert_invalid_with(source, "目的から今回の差し戻し指摘へ正しく参照する")

    def test_later_rework_finding_must_be_outside_background(self) -> None:
        source = make_rework_regression_report()
        finding = re.search(r'<li id="rework-finding-1".*?</li>', source, re.DOTALL)
        self.assertIsNotNone(finding)
        assert finding is not None
        source = source.replace(finding.group(0), "", 1)
        source = source.replace("</span></p></section>", finding.group(0) + "</span></p></section>", 1)
        self.assert_invalid_with(source, "後の差し戻し指摘は背景ではなく補足情報")

    def test_long_prose_link_fails(self) -> None:
        self.assert_invalid_with(make_report(long_link=True), "長い文章をリンクにせず")

    def test_work_items_have_a_seven_item_limit(self) -> None:
        self.assert_invalid_with(make_report(too_many_work_items=True), "やったことは7項目以内")

    def test_completion_evidence_has_a_seven_item_limit(self) -> None:
        self.assert_invalid_with(make_report(too_many_evidence_items=True), "完了の根拠は7項目以内")

    def test_opening_has_a_total_character_limit(self) -> None:
        self.assert_invalid_with(make_report(opening_over_limit=True), "冒頭4区分と注記は1200字以内")

    def test_purpose_has_at_most_two_sentences(self) -> None:
        self.assert_invalid_with(make_report(purpose_three_sentences=True), "目的は1〜2文")

    def test_nested_opening_blocks_fail(self) -> None:
        self.assert_invalid_with(make_report(nested_opening_block=True), "別ブロック")

    def test_bare_issue_number_fails(self) -> None:
        self.assert_invalid_with(make_report(bare_issue_number=True), "Issue番号・PR番号")

    def test_issue_number_follows_title(self) -> None:
        self.assert_invalid_with(make_report(title_number_first=True), "正式タイトルを先に置き")

    def test_issue_number_link_matches_displayed_number(self) -> None:
        self.assert_invalid_with(make_report(bad_number_link=True), "表示とリンク先が一致しない")

    def test_v7_out_of_scope_conflicts_are_in_manual_inspection(self) -> None:
        skill = Path(__file__).resolve().parents[1] / "SKILL.md"
        source = skill.read_text(encoding="utf-8")
        self.assertIn("対象外・未実施", source)
        self.assertIn("完了の根拠・証跡", source)
        self.assertIn("食い違わないかも照合する", source)

    def test_old_summary_sections_are_rejected(self) -> None:
        source = make_report().replace(
            '<section id="supplemental-info">',
            '<section id="overall-picture"><h2>成果物の全体像</h2></section>'
            '<section id="supplemental-info">',
        )
        self.assert_invalid_with(source, "区分が必須の6つ")

    def test_historical_mention_of_retired_section_is_allowed(self) -> None:
        source = make_report().replace(
            "Issue #235の要件: 証拠を見せる。",
            "Issue #235の要件: 旧版の総合結論区分を廃止する。証拠を見せる。",
        )
        self.assert_valid(source)

    def test_broken_evidence_link_fails(self) -> None:
        self.assert_invalid_with(make_report(bad_internal_link=True), "参照先がない")

    def test_evidence_card_has_exact_three_rows(self) -> None:
        self.assert_invalid_with(make_report(bad_card_rows=True), "3行にする")

    def test_evidence_record_row_needs_primary_source_link(self) -> None:
        self.assert_invalid_with(make_report(bad_record_link=True), "記録行に根拠リンク")

    def test_duplicate_ids_fail(self) -> None:
        self.assert_invalid_with(make_report(duplicate_id=True), "idが重複")

    def test_empty_image_alt_fails(self) -> None:
        source = make_report().replace('alt="検査画面"', 'alt=""')
        self.assert_invalid_with(source, "altがない")

    def test_hidden_content_is_rejected(self) -> None:
        self.assert_invalid_with(make_report(hidden_content=True), "details・summary")

    def test_vague_words_are_rejected(self) -> None:
        self.assert_invalid_with(make_report(banned_word=True), "曖昧な省略")

    def test_banned_plain_style_is_rejected(self) -> None:
        self.assert_invalid_with(make_report(bad_style=True), "文体は")

    def test_polite_style_is_rejected(self) -> None:
        for sentence in ["旧版は読みやすいです。", "旧版は読みやすくなります。"]:
            source = make_report().replace("完了報告を読みやすくする。", sentence)
            self.assert_invalid_with(source, "文体は")

    def test_plain_past_verbs_ending_in_da_are_allowed(self) -> None:
        for sentence in ["担当者が確認記録を読んだ。", "担当者が画面を泳いだ。"]:
            source = make_report().replace("完了報告を読みやすくする。", sentence)
            self.assert_valid(source)

    def test_copula_da_is_still_rejected(self) -> None:
        source = make_report().replace("完了報告を読みやすくする。", "これは大切な確認だ。")
        self.assert_invalid_with(source, "文体は")

    def test_official_issue_title_is_not_subject_to_prose_rules(self) -> None:
        source = make_report().replace("docs: 確認HTMLの形と証拠を直す", "docs: 回帰テストを追加する")
        self.assert_valid(source, official_title="docs: 回帰テストを追加する")

    def test_ai_done_claim_is_rejected(self) -> None:
        self.assert_invalid_with(make_report(ai_done_claim=True), "AIによるDone可否")

    def test_feedback_finding_pending_for_po_passes(self) -> None:
        self.assert_valid(make_report(feedback_present=True, feedback_decision="pending"))

    def test_feedback_rejected_by_po_is_recordable(self) -> None:
        self.assert_valid(make_report(feedback_present=True, feedback_decision="rejected_by_po"))

    def test_ai_cannot_reject_feedback(self) -> None:
        self.assert_invalid_with(
            make_report(feedback_present=True, feedback_decision="rejected_by_ai"),
            "指摘の採否をAIが決めず",
        )

    def test_feedback_needs_a_source_link(self) -> None:
        self.assert_invalid_with(
            make_report(feedback_present=True, feedback_source_link=False),
            "各指摘に内容と一次資料へのリンク",
        )

    def test_milestone_keeps_action_field(self) -> None:
        source = (
            '<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>'
            '<body data-report-kind="milestone" data-action-needed="false">'
            '<div id="actions"><h2>あなたがすること</h2><p>なし</p></div></body></html>'
        )
        errors, _ = validate_template.validate_structure(source)
        self.assertEqual([], errors)

    def test_template_has_required_safeguards(self) -> None:
        template = Path(__file__).resolve().parents[1] / "assets" / "confirmation.html"
        source = template.read_text(encoding="utf-8")
        self.assertNotIn('id="overall-picture"', source)
        self.assertNotIn('id="overall-conclusion"', source)
        self.assertIn('class="issue-title"', source)
        self.assertIn('class="issue-number"', source)
        self.assertIn('id="opening-note"', source)
        self.assertIn("PR #{{pr_number}}</a>は未マージ。対象外:", source)
        self.assertIn("未実施:", source)
        self.assertIn('data-visual-change="{{true_or_false}}"', source)
        self.assertIn('data-visual-comparison="true"', source)
        self.assertIn('href="{{canonical_primary_source_url}}"', source)
        self.assertIn('href="#evidence-1">[証跡1]</a>', source)
        self.assertIn('id="origin-issue"', source)
        self.assertIn('data-chain-problem="true"', source)
        self.assertIn('data-origin-issue-number=', source)
        self.assertIn('data-origin-source=', source)
        self.assertIn('data-chain-purpose="true"', source)
        self.assertIn('data-rework-finding-refs=', source)
        self.assertIn('data-regression-key=', source)
        self.assertIn('data-test-refs=', source)
        self.assertIn('data-purpose-refs="purpose-1"', source)
        self.assertIn('data-work-refs="{{work_item_ids_checked_by_this_card}}"', source)
        self.assertIn('id="requirement-coverage"', source)
        self.assertIn('id="pull-request-status"', source)
        self.assertIn('id="out-of-scope"', source)
        self.assertIn('id="feedback-findings"', source)
        self.assertIn('id="revision-findings"', source)
        self.assertIn('data-rework-finding="true"', source)
        self.assertIn('class="evidence-card"', source)
        self.assertIn('id="supplemental-info"', source)
        self.assertIn("報告用の題名や質問への回答で置き換えない", source)

    def test_first_look_rules_cover_failure_mapping_tests_and_memory(self) -> None:
        skill = Path(__file__).resolve().parents[1] / "SKILL.md"
        workflow = Path(__file__).resolve().parents[4] / "docs" / "project-workflow.md"
        skill_text = skill.read_text(encoding="utf-8")
        workflow_text = workflow.read_text(encoding="utf-8")
        for text in [skill_text, workflow_text]:
            self.assertIn("不備を一つずつ", text)
            self.assertIn("自動テスト", text)
            self.assertIn("シグマの記憶", text)
            self.assertIn("最初に起票された", text)
            self.assertIn("後の差し戻し", text)

    def test_scope_and_proof_grouping_rules_cover_issue_wide_outcomes(self) -> None:
        skill = Path(__file__).resolve().parents[1] / "SKILL.md"
        text = skill.read_text(encoding="utf-8")
        for phrase in [
            "直近の修正だけを報告しない",
            "URLと正式タイトルの照合",
            "字数と項目数の上限",
            "指摘をPO判断まで残す扱い",
            "最初の起点と後の指摘を分ける扱い",
            "同じ順番の同じ件数のリストにしない",
            "確かめた事実だけ",
            "一次資料の絶対URL",
        ]:
            self.assertIn(phrase, text)

    def test_requirement_inventory_moved_into_opening_fails(self) -> None:
        source = make_report()
        match = re.search(r'<div id="requirement-coverage">.*?</div>', source, re.DOTALL)
        self.assertIsNotNone(match)
        assert match is not None
        coverage = match.group(0)
        source = source.replace(coverage, "", 1)
        source = source.replace(
            '</section><section id="completion-evidence">',
            f'{coverage}</section><section id="completion-evidence">',
            1,
        )
        self.assert_invalid_with(source, "対象Issueの要件一覧は補足情報に置く")


if __name__ == "__main__":
    unittest.main()
