# Codex の記録と更新

Codex が受注者の場合に使う。SP の決め方は SKILL.md に従う。GitHub の Issue 読み取り・コメント・更新ツールで対象 Issue に結果と根拠を記録し、PO 起票の本文は編集しない。

Projects の値は、`PROJECTS_PAT` を使う GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` で読む。Projects の `Status`・`priority`・`assign` とスプリントを全ページ取得する。`gh project` や GitHub REST API に Projects の読み取りを切り替えない。

SP を反映するには認可された Projects MCP の書き込み機能を使い、変更後の値を読み戻す。利用できない場合は未更新として止め、成功済み・未実施・再開条件を返す。Issue の assignees を Projects の `assign` の代わりにしない。
