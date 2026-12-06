# Codex が受注者の場合の操作

選定の共通規則と記録は [SKILL.md](../SKILL.md) と [導出規則](ordering.md) に従う。Codex が受注者として選定を担う場合にこの手順を使う。[受注者の手順](receiver.md)に従って一回の作業を完了し、依頼者へ結果を報告する。担当や権限が不明なら推測しない。

## 読み取り

1. 専用 Issue の番号を依頼または正本・記録から確認する。特定できなければ止める。前回の選定記録と対象 Issue の本文・依存先の成果を、利用可能な GitHub の Issue 読み取り手段で取得する。全ページを読み、取得失敗は止める。
2. Projects の読み取りは[共通の取得手順](../../issue-preparation/references/project-reading.md)に従い、`PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。対象 Issue を照合するための `Status` と、選定後の更新に使う `assign` を全ページから取得し、取得時点を残す。
3. 前提・期限・影響・現在の手間の記録が不足していれば、資料と関係者に確認し、確定した事実を Issue 本文の `## 着手順の入力` 節へ書いて読み直す。影響の対象は Issue 番号のほか、名前付き作業や既存成果物も記録できる。それぞれに停止・やり直しの結果と、いつ起きるかの根拠を記録する。「現在の手間」を「はい」とするには、発生日時・増えた作業・記録先・同じ手順が続く根拠をすべて記録する。節の追加・更新は[導出規則](ordering.md#入力と正本)の範囲に限り、その他の本文は変更しない。導出目的・対象集合・入力時点を記録し、実選定では評価期間とスプリント開始記録も確認する。未確定の扱いは共通手順に従う。

## 選定結果の更新

1. 一件の実際の選定を行う依頼では、選択直前に Issue とボードを再取得する。変更があれば選び直す。計画順の導出だけを頼まれた場合は Status と assign を更新しない。
2. 選定理由を専用 Issue と対象 Issue に記録する。Projects の Status と assign の変更には、認可された GitHub 公式リモート MCP の `projects_write` を使う。`update_project_item` に owner、project_number、対象 Issue の owner・repository・番号と `updated_field` を指定し、Status を In Progress、assign を決定済みの担当にそれぞれ設定する。フィールド名と選択肢は事前に `projects_list` の `list_project_fields` で確認する。Issue assignees は Projects の assign の代用にしない。
3. 両 Issue とボードを読み戻し、選定理由・Status・assign を確認する。片方の更新失敗や結果不明の場合は選定完了とせず、成功済み・未実施・再開方法を記録する。送信結果が不明な記録は再取得してから再試行する。MCP の書き込みが使えない場合は未更新として止め、依頼者へ状況と再開条件を報告する。

この環境では公式 MCP によるボード読み取りを確認済み。Projects の書き込み手順はツールの公開された入力仕様に基づき、実際の更新は未検証である。
