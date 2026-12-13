# 実装担当の記録と更新

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

実装担当が受注者の場合に使う。SP の決め方は SKILL.md に従う。GitHub の Issue 読み取り・コメント・更新ツールで対象 Issue に結果と根拠を記録し、PO 起票の本文は編集しない。

Projects の読み取りは[Projects の取得手順](../../issue-preparation/references/project-reading.md)に従い、`PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。Projects の SP を全ページ取得する。`gh project` や GitHub REST API に Projects の読み取りを切り替えない。

SP を反映するには認可された Projects MCP の書き込み機能を使い、変更後の値を読み戻す。利用できない場合は未更新として止め、成功済み・未実施・再開条件を返す。Issue の assignees を Projects の `assign` の代わりにしない。
