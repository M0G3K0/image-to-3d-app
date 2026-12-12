---
issue: 120
coverage_status: complete
coverage_start: issue-39
coverage_end: 2026-12-11
checked_sources: issue-body, all-comments, predecessor-issues, related-prs
comment_counts: "39=5/5, 94=5/5, 120=40/40"
issue_comment_count: 40
latest_comment_id: 7623864274
checked_at: 2026-12-11
---

# Issue #120 の経緯記録

## 対象と確認範囲

- 対象: [Issue #120「PO確認HTMLの様式と作り方を、シグマの記憶だよりにしない仕組みにする」](https://github.com/M0G3K0/image-to-3d-app/issues/120)
- 起点: [Issue #39「人間向け証跡HTMLの作り方」](https://github.com/M0G3K0/image-to-3d-app/issues/39)
- 形式喪失の実例: [Issue #94「『確認してから決める』項目の棚卸しと、実装先行への切り替え判断」](https://github.com/M0G3K0/image-to-3d-app/issues/94)
- 確認日: 2026-12-11
- 確認範囲: 上記3 Issue の本文と全コメント。GitHub公式読み取りツールで取得し、Issue #39 は5件中5件、Issue #94 は5件中5件、Issue #120 は40件中40件を時系列で照合。Issue #120の最新コメントIDは7623864274。
- 確認した関連PR: #63、#182、#195、#197、#199、#200、#230、#233、#234、#237、#255、#257。各URLはコメント本文から拾い、GitHubのPR情報を照合した。
- 位置づけ: 2026-12-11の最新コメントまでにGitHubへ記録された決定・差し戻し・確認結果をまとめたもの。今回の生成手順も、対象Issueの一次資料とこの経緯記録を照合してから実行する。

## Issue #39: 証跡HTMLの提案から、現在の確認HTMLを仕組み化する方針へ

| 日時 | 決定・変更 | 一次資料 |
|---|---|---|
| 2026-12-01 | 人が後から判断の経緯を追うためのHTMLを検討するIssueとして起票。記録する内容、生成元、保存、Issueや正式文書との役割分担が論点。 | [Issue #39 本文](https://github.com/M0G3K0/image-to-3d-app/issues/39) |
| 2026-12-02 | 「証跡HTML」の目的、保存場所、判断時に必要な内容、原本へのリンク、作成とレビューの役割を確定。内容をPR #63で運用文書へ反映したと記録。 | [確定コメント](https://github.com/M0G3K0/image-to-3d-app/issues/39#issuecomment-7329630966)・[PR #63反映の記録](https://github.com/M0G3K0/image-to-3d-app/issues/39#issuecomment-7329682477) |
| 2026-12-02 | POは独立した証跡HTMLの仕組みを不採用と決定。すでに使っているPO確認HTMLが同じ役割を担うため、その様式と作り方を仕組み化する後続としてIssue #120を指定。新しい仕組みの成果物そのものではなく、役割を引き継ぐ判断。 | [PO決定コメント](https://github.com/M0G3K0/image-to-3d-app/issues/39#issuecomment-7341541100) |
| 2026-12-05 | 設計完了と実装完了を混同しない扱いを記録し、子Issue #224への切り分けを記録。その後、子Issueの状態を訂正。これはIssue #39の周辺状態であり、#120のHTML様式の決定を変更していない。 | [扱いの変更](https://github.com/M0G3K0/image-to-3d-app/issues/39#issuecomment-7430341307)・[訂正](https://github.com/M0G3K0/image-to-3d-app/issues/39#issuecomment-7430382384) |

## Issue #94: 形式喪失が起きた状況

Issue #94は「確認してから決める」項目を棚卸しし、実装先行へ切り替えるかを決める作業だった。Issue本文は対象を確定済みの検討記録に限定している。

| 日時 | 決定・変更 | 一次資料 |
|---|---|---|
| 2026-12-02 | #22〜#37の記録から、実測や実例を待っている項目と実装を後回しにしている項目を抽出し、判断案を作る作業を開始。 | [Issue #94 本文](https://github.com/M0G3K0/image-to-3d-app/issues/94)・[開始記録](https://github.com/M0G3K0/image-to-3d-app/issues/94#issuecomment-7339468771) |
| 2026-12-02 | 棚卸しと判断結果を確定。 | [確定記録](https://github.com/M0G3K0/image-to-3d-app/issues/94#issuecomment-7339551254) |
| 2026-12-02 | 実機通し確認は途中で止めず、V1対応がすべてマージされた後の独立確認にするとのPO判断を記録。 | [PO確認1](https://github.com/M0G3K0/image-to-3d-app/issues/94#issuecomment-7345460030) |
| 2026-12-02 | 上記判断を追う独立Issue #179を起票したと記録。 | [起票記録](https://github.com/M0G3K0/image-to-3d-app/issues/94#issuecomment-7345468301) |
| 2026-12-02 | 実装先行への切り替えと、その結果を独立Issueで残す方法についてPOの確認を記録。 | [PO確認2・3](https://github.com/M0G3K0/image-to-3d-app/issues/94#issuecomment-7345499219) |

## Issue #120: 起票時の目的と最初の要件

Issue #120の本文では、#39の独立した証跡HTML案は不採用になったが、人が判断するために決定・理由・判断材料をまとめる役割は、既存のPO確認HTMLが担っていると説明する。最初の目的は、その既存形式をシグマの記憶だよりにせず、Issueの記録を根拠に仕組み化すること。初期の完了条件は、正本が置かれ、次のPO確認をその仕組みから作れることだった。

| 日時 | 決定・変更 | 一次資料 |
|---|---|---|
| 起票時 | #39から引き継ぐのは独立HTMLの設計ではなく、「人が判断するための確認材料をまとめる役割」。様式と作り方を記憶に頼らない仕組みにする。 | [Issue #120 本文](https://github.com/M0G3K0/image-to-3d-app/issues/120) |
| 2026-12-02 | 保持・処分の話はIssue #156へ分け、#120を様式と作り方に限定。 | [範囲の分割](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7343144737) |
| 2026-12-02 | #94のHTMLを上書き再作成した際に元の形式が失われ、復元できなかった事実を記録。49件の既存HTMLを参考に復旧した。これは#120が必要になった直接の事故記録。 | [形式喪失の実例](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7345378076) |
| 2026-12-02 | 当時の優先度を再判定。後の優先度廃止前の履歴として保存されており、現在の順序付けルールではない。 | [当時の判定](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7346915600) |
| 2026-12-02 | 再判定レビューHTMLには判定方法と個々の決断理由が必要との指摘を要件へ追加。 | [HTMLの判定材料に関する指摘](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7348631676) |
| 2026-12-02 | 前の記録を訂正。確認HTMLのタブ順は着手順ではなく表示順であり、表示順を優先順位の根拠として説明しない。 | [表示順の訂正](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7348922172) |
| 2026-12-02 | 各IssueのDoDと、その文書だけで判断できる材料を含める要件を追加。Issueの長文コメントを読み手に探させない。 | [DoD記載の指摘](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7349014156) |
| 2026-12-04 | 入口からのIssue準備記録に、正本を置き次回の確認で使うこと、各対象のDoDと決断理由を含める案を記録。コメント本文の日付は2026-12-04。 | [Issue準備の記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7391082405) |
| 2026-12-04 | 継続方式の再判定を記録。当時は以前の照合記録を土台に変化点を再確認する方針だった。これは当時の進行記録で、後のPR累積範囲を縮める指示ではない。 | [継続方式の記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7398964116) |
| 2026-12-05 | 新基準で優先度を再判定。当時の履歴であり、優先度廃止後の現行規則として使わない。 | [新基準での判定](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7432211908) |

## Issue #120: DoDの確定と正本・作業手順の設計

| 日時 | 決定・変更 | 一次資料 |
|---|---|---|
| 2026-12-06 | POの指摘から、HTMLで提示すること、判断方法と理由を示すこと、各対象のDoDを含めること、判断依頼の形を揃えること、報告冒頭の行動欄などの要件を追加。 | [要件追加](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7455744743) |
| 2026-12-06 | DoD案を提示。正本と実例、様式要件を事前に確定してから設計へ進むことにした。 | [DoD案](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7455833163) |
| 2026-12-06 | Codexとのグリル後、DoDを確定。記憶や口頭補足なしで作成できること、様式要件、実例での受け入れを判定対象とした。 | [DoD確定](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7456470246) |
| 2026-12-06 | 専用スキル、唯一のひな形、運用文書からの入口、担当別手順を設ける設計を確定。 | [正本の設計確定](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7456553967) |
| 2026-12-06 | POが作業結果で確認したい内容とAI間の進め方を、全体像を知らない読み手へ伝える要件として追加。 | [確認したい内容の更新](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457032894) |
| 2026-12-06 | グリル結果を記録。DoDとIssue目的の対応、状態の区分、HTMLを提示物として扱い恒久記録はIssueに置くこと、実環境確認のDone基準などを決めた。 | [グリル結果](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457336736) |
| 2026-12-06 | スキルを使わず成果物を組み立てていたこと、ひな形が様式を機械的に固定できていなかったことを原因として記録。テンプレートの固定と自動検査が必要とした。 | [進め方と原因](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457361782) |
| 2026-12-06 | DoDグリルからボード更新までのAI二者の流れを、実物を作らない模擬で確かめる範囲を追加。 | [模擬確認の範囲](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457364928) |
| 2026-12-06 | 確認HTMLでは、その場で初めて使う言葉を説明するか、共有済みの言葉へ直す恒常ルールを追加。 | [言葉づかいの規則](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457370957) |

## Issue #120: 模擬確認とHTMLの差し戻し各ラウンド

| 日時・ラウンド | 結果・変更 | 一次資料 |
|---|---|---|
| 2026-12-06・模擬1 | 8段階をなぞり、DoDの終了条件、実装依頼の入口、作業中のHTML下書き、条件ごとの証拠受け渡し、停止時の立て直しに不足を発見。 | [模擬1の結果](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457857739) |
| 2026-12-06 | 改善のたびに模擬を繰り返し、対象範囲の接続が確認できるまで続けるようPOが指示。 | [反復の指示](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7457924535) |
| 2026-12-06・模擬2 | PR #234へ段階2・5・6と立て直しを追加。2回目の模擬ではPR #234の担当範囲に穴がなく、段階1はPR #230の担当として残した。 | [模擬2と改善](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7458554772) |
| 2026-12-06・第3ラウンド | 第三者採点を確認し、役割・作成者、独立再作成、成果物の説明、根拠の限界、用語と合否対象、リンクなどの指摘を採用。不採用理由も記録。 | [採点後の採否](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7458814618) |
| 2026-12-06・模擬4 | モック第4回でPR #234の担当範囲に新しい穴がないと記録。点検表とひな形の合否対象・照合記録の扱いを修正。 | [グリルと模擬4](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7459305193) |
| 2026-12-07 | 新規チャットで独立作成を実施し、当時の正本からHTMLを作成できたと記録。コメント本文の日付は2026-12-07。 | [独立試験](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7459866214) |
| 2026-12-07・第2採点 | HTMLの重複、記録数の誤り、ブランチリンク、役割のねじれ、成果物説明、未定義語、照合記録担当などの不足を記録。 | [第2採点後の進め方](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7459941474) |
| 2026-12-07・模擬5 | v2を再度グリルし、PR #234の正本を修正。DoD状態の過去判定と正本版の混同を訂正し、模擬第5回と再生成を記録。 | [v2グリルと模擬5](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7460681919) |
| 2026-12-07 | 現行正本から独立に作成したHTMLが検査を通ったと記録。 | [現行正本での独立作成](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7461086518) |
| 2026-12-07 | 地の文だけでは情報を探しにくいとの指摘を受け、構造と文体を改訂。 | [形式の再構成](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7462837692) |
| 2026-12-07 | DoD条件の状態はCodexとシグマが根拠から判定し、POの未読を理由に未確認としないよう訂正。 | [状態判定の規則](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7466255643) |
| 2026-12-07 | その規則をPR #234へ反映し、検査と軽い模擬、HTML再生成を確認したと記録。 | [反映と照合](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7466692509) |
| 2026-12-07 | 「あなたがすること」欄の扱いと、画面証拠の埋め込みを次のHTML改訂要件として記録。 | [次の改訂要件](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7466852579) |
| 2026-12-07 | #235要件を反映したHTMLを提示したと記録。 | [改訂版の提示](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7468902989) |
| 2026-12-08 | POの意図を読み違えてIssueを分割したことを訂正し、#235・#236・#254・#256を完了ではなく#120への集約として扱うと確定。以降は同じIssue内で差し戻しの版を重ねる。 | [集約記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7517667515) |
| 2026-12-08 | PR #257で旧検査・ひな形・正本の不足を調べて修正し、HTMLを再生成したと記録。v3にあった6件の問題と、当時のv7に残った別問題（冒頭1,944字で上限1,200字超過）を区別。初見チェックや独立再作成の範囲も記録。 | [PR #257と再生成の照合記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7519195506) |
| 2026-12-11 | 新規チャットで初見チェックを2回行い、各版で伝わった点と残った指摘を記録。第2回ではIssue #39からIssue #94への順序は読めたが、背景の密度、履歴手順が要る理由、比較対象、シグマの役割が残った。 | [2回分の初見チェック記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7612897588) |
| 2026-12-11 | 新しい再生成版で初見チェックを実施。背景と目的の因果は伝わった一方、確認済みと未確認の区別、資料だけで作れた根拠、各仕組みの検証範囲、背景の必要性と情報密度、比較で確かめた内容に指摘が残った。 | [再生成版の初見チェック記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7614061594) |
| 2026-12-11 | 独立作成した初版の初見チェックを実施。困りごと・目的・変更範囲・分量と大筋のつながりは伝わった。仕組み全体の動作根拠、残件の見え方、作業項目の言葉、画面で確かめた内容、一次資料との一致確認に5点の指摘。題名末尾、項目数、やったことと検証の混在も形式差として記録。 | [独立作成初版の初見チェック](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7615649244) |
| 2026-12-11 | 独立作成の直し版で初見チェックを実施。目的に記した独立生成の結果が根拠にない点、依頼者と受注者の流れの説明、見逃し対象、仕組み全体の根拠、担当の説明に5点の指摘。最終版で独立生成の結果と見逃しの内訳を補い、指摘をすべて記録するよう指定。 | [独立作成直し版の初見チェック](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7616361275) |
| 2026-12-11 | 独立生成候補r3の初見チェックを実施。困りごと・目的・範囲は伝わったが、受け渡し手順の根拠、過去の確認記録の役割、用語と列挙の密度、画面証拠の理由に指摘が残った。 | [独立生成候補r3の初見チェック](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7618753716) |
| 2026-12-11 | 背景と目的の固定文、およびImpeccableの見た目検査が未実施である理由を記録。背景は2文、目的は1文として、今後の生成でそのまま使う。 | [固定文と未実施理由](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7623864274) |

## 関連するPRの確認

| PR | 記録上の役割 | 2026-12-11の状態確認 |
|---|---|---|
| [PR #63](https://github.com/M0G3K0/image-to-3d-app/pull/63) | #39で確定した証跡HTMLの運用文書を反映。その案は後にPOが不採用とした。 | マージ済み |
| [PR #182](https://github.com/M0G3K0/image-to-3d-app/pull/182) | 優先度判定方法の正本反映として#120コメントに記載。 | マージ済み |
| [PR #195](https://github.com/M0G3K0/image-to-3d-app/pull/195)、[#197](https://github.com/M0G3K0/image-to-3d-app/pull/197)、[#199](https://github.com/M0G3K0/image-to-3d-app/pull/199)、[#200](https://github.com/M0G3K0/image-to-3d-app/pull/200) | 当時の優先度判定スキルの入力・形式・材料に関する変更として#120の準備記録から参照。現在のHTML生成規則ではない。 | すべてマージ済み |
| [PR #230](https://github.com/M0G3K0/image-to-3d-app/pull/230) | DoDグリルの開始条件に関する段階1の担当先として記録。 | オープン、未マージ |
| [PR #233](https://github.com/M0G3K0/image-to-3d-app/pull/233) | PO確認HTMLの最初の専用スキルを追加。 | マージ済み |
| [PR #234](https://github.com/M0G3K0/image-to-3d-app/pull/234)、[#237](https://github.com/M0G3K0/image-to-3d-app/pull/237)、[#255](https://github.com/M0G3K0/image-to-3d-app/pull/255) | 後続の正本・ひな形・検査・情報設計の改訂。 | オープン、未マージ |
| [PR #257](https://github.com/M0G3K0/image-to-3d-app/pull/257) | #120へ集約された差し戻しの現在の仕組み改訂。 | 状態と最新のheadは生成時に[PR #257の一次資料](https://github.com/M0G3K0/image-to-3d-app/pull/257)から再取得する。 |

## 完全性の確認結果

- [Issue #39](https://github.com/M0G3K0/image-to-3d-app/issues/39): 本文と5コメントを取得。最初の提案、PR #63への反映、不採用決定、#120へ役割を引き継ぐ流れを確認。
- [Issue #94](https://github.com/M0G3K0/image-to-3d-app/issues/94): 本文と5コメントを取得。作業の開始、判断、後続Issueの切り出しと訂正を確認。[#120の事故記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7345378076)が、HTMLの形式喪失の具体的な一次記録。
- [Issue #120](https://github.com/M0G3K0/image-to-3d-app/issues/120): 本文と40コメントを取得。最新コメントIDは7623864274。すべてを確認し、関連する決定・差し戻し・検証結果を上の時系列表にまとめた。DoD案と確定、様式設計、模擬1〜5、第三者評価、独立作成、文体・状態判定の改訂、Issue分割の集約、PR #257での改訂、2026-12-11の初見チェック記録、固定文と未実施理由を含む。
- 各一覧はコメントの全件数と照合した。コメントがない期間や、GitHubに記録されていないチャット上の指示を、GitHub上の事実として補っていない。
- 旧優先度判定は経緯として残し、現在の方針として使わない。PR #182を含む関連PRの状態は、GitHubのPR情報で照合した。

## 生成時に守る範囲

再生成では、#120全体の目的と累積した仕組みの成果を扱う。直近のPR差分だけを「やったこと」にしない。背景は起票時の困りごと、後からの差し戻し・版の指摘は補足情報または検証結果として分ける。本文・証拠に書く事実は各一次資料のリンク先で再確認する。

## 今回の作業にだけ適用するチャット指示

次の決定・指示はチャットで受け取ったもので、Issueコメントではない。GitHubの一次資料として扱わず、出所を区別して残す。

| 日付 | 決定 | 出所 |
|---|---|---|
| 2026-12-10 | POはImpeccableをHTMLの見た目確認、Yomiyasu拡張を文章の確認に分け、固定した理想サンプルを生成と検品の両方で使うと確認。 | シグマが転送したPO指示。チャット記録で、GitHub URLなし。 |
| 2026-12-11 | このラウンドの「3回」は今回だけに適用する。継続ラウンド全体やSKILL.md・シグマ手順に恒常的な試行上限を設けない。 | この作業スレッドでの利用者回答。GitHub URLなし。 |
| 2026-12-11 | 背景は固定理想サンプルどおり2文とする。背景・目的を各1文にする提案は、固定サンプルと衝突する範囲で採用しない。 | この作業スレッドでの利用者回答。GitHub URLなし。 |
| 2026-12-11 | 「シグマ」を「依頼者」へ置き換えない。役割名はプロジェクトの実態として維持し、HTML冒頭で意味を短く補う。 | シグマが転送したPO裁定。GitHub URLなし。 |
| 2026-12-11 | Geminiレビューに基づく修正を行う。初見チェックの既存2回分はコメントURL付きの一次資料として使い、新しい冒頭の初見チェックはシグマが行う。 | この作業スレッドでの利用者指示と[既存の初見記録](https://github.com/M0G3K0/image-to-3d-app/issues/120#issuecomment-7612897588)。 |

