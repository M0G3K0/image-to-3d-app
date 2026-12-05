# Codex が受注者の場合の操作

共通の進行は[受注者の手順](receiver.md)に従う。Issue 操作には利用可能な GitHub 公式ツールを使い、Projects の取得・更新は下記の専用手順に従う。

## Issue の作成と読み戻し

1. GitHub の Issue 検索・一覧から、同じ目的の既存 Issue を確認する。PR は Issue 候補から除く。
2. AI が起票する本文には、依頼で分かっている目的・前提・未決事項を記す。依頼者が決めていない仕様や理由を補わない。
3. GitHub の `github_create_issue` を使い、指定リポジトリに一件だけ作成する。結果から番号と URL を控え、`github_fetch_issue` で本文を読み戻す。
4. 作成結果が不明な場合は、同じタイトル・目的の Issue を検索してから再開する。重複の可能性を解消できなければ再作成しない。

## Projects の取得・登録・更新

Projects の読み取りには `PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。`projects_list` の `list_project_items` で対象 Issue の登録とフィールド値を確認し、全ページを読む。`gh project` や GitHub REST API に Projects の読み取りを切り替えない。

新しい Issue は Auto-add の登録を確認する。未登録なら GitHub 公式 Projects MCP の書き込み機能で追加する。利用できない場合は未登録のまま止め、シグマへ理由と再開条件を返す。Projects の Status・priority・SP・assign の変更は、各下位スキルで許可された担当と手順に従う。更新後は `list_project_items` で読み戻す。

準備記録や本文の「現在の方針」は GitHub の Issue コメント・更新ツールで反映し、毎回 Issue を読み戻す。部分失敗は成功済み・未実施・結果不明を分け、依頼者へ報告する。Issue の assignees と Projects の assign を混同しない。
