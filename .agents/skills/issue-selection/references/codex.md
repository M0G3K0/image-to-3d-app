# Codex が受注者の場合の操作

選定の共通規則と記録は [SKILL.md](../SKILL.md) と [導出規則](ordering.md) に従う。Codex が受注者として選定を担う場合にこの手順を使う。[受注者の手順](receiver.md)に従って一回の作業を完了し、依頼者へ結果を報告する。担当や権限が不明なら推測しない。

## 読み取り

1. 専用 Issue の番号を依頼または正本・記録から確認する。特定できなければ止める。前回の選定記録と対象 Issue の本文・依存先の成果を、利用可能な GitHub の Issue 読み取り手段で取得する。全ページを読み、取得失敗は止める。
2. Projects の読み取りは `PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。`projects_list` の `list_project_items` に owner、project_number、`field_names`（少なくとも `Status`、`priority`、`assign` とスプリント）を指定する。`pageInfo` の次ページがなくなるまで取得する。全ページの Issue 番号・対象集合・フィールド値と取得時刻を残す。`gh project` や GitHub REST API に Projects の読み取りを切り替えない。priority は値の確認と記録に使い、順序の比較には使わない。
3. 前提・期限・後回しにした影響の記録が不足していれば、資料と関係者に確認し、確定した事実を Issue 本文の定型記録へ書いてから読み直す。待機回数や長く待つ仕事を選ぶ機会の記録は使わない。未確定の扱いは共通手順に従う。

## 選定結果の更新

1. 一件の実際の選定を行う依頼では、選択直前に Issue とボードを再取得する。変更があれば選び直す。計画順の導出だけを頼まれた場合は Status と assign を更新しない。
2. 選定理由を専用 Issue と対象 Issue に記録する。Projects の Status と assign の変更には、認可された GitHub 公式リモート MCP の `projects_write` を使う。`update_project_item` に owner、project_number、対象 Issue の owner・repository・番号と `updated_field` を指定し、Status を In Progress、assign を決定済みの担当にそれぞれ設定する。フィールド名と選択肢は事前に `projects_list` の `list_project_fields` で確認する。Issue assignees は Projects の assign の代用にしない。
3. 両 Issue とボードを読み戻し、選定理由・Status・assign を確認する。片方の更新失敗や結果不明の場合は選定完了とせず、成功済み・未実施・再開方法を記録する。送信結果が不明な記録は再取得してから再試行する。MCP の書き込みが使えない場合は未更新として止め、依頼者へ状況と再開条件を報告する。

この環境では公式 MCP によるボード読み取りを確認済み。Projects の書き込み手順はツールの公開された入力仕様に基づき、実際の更新は未検証である。
