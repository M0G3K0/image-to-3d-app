# 実装担当が受注者の場合の操作

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

共通の進行は[受注者の手順](receiver.md)に従う。Issue 操作には利用可能な GitHub 公式ツールを使い、Projects の取得・更新は下記の専用手順に従う。

## Issue の作成と読み戻し

1. GitHub の Issue 検索・一覧から、同じ目的の既存 Issue を確認する。PR は Issue 候補から除く。
2. AI が起票する本文には、依頼で分かっている目的・前提・未決事項を記す。依頼者が決めていない仕様や理由を補わない。
3. GitHub の `github_create_issue` を使い、指定リポジトリに一件だけ作成する。結果から番号と URL を控え、`github_fetch_issue` で本文を読み戻す。
4. 作成結果が不明な場合は、同じタイトル・目的の Issue を検索してから再開する。重複の可能性を解消できなければ再作成しない。

## Projects の取得・登録・更新

Projects の読み取りは[Projects の取得手順](project-reading.md)に従う。接続には `PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。準備確認では Status と SP のフィールドを取得する。

新しい Issue は Auto-add の登録を確認する。未登録なら GitHub 公式 Projects MCP の書き込み機能で追加する。利用できない場合は未登録のまま止め、進行管理担当へ理由と再開条件を返す。Projects の Status・SP・assign の変更は、各下位スキルで許可された担当と手順に従う。読み取りと更新後の読み戻しには、共通手順の `list_project_items` を使う。

準備記録は GitHub の Issue コメントツールで投稿する。「現在の確定事項」と `## 着手順の入力` は Issue 本文の管理対象として更新し、背景・目的・確定したDoDを本文に含める。決定コメントは根拠として参照するが、現行のDoDをコメントだけに置かない。PO 起票の本文でもこの2節以外は編集しない。更新後は Issue を読み戻し、管理対象以外の本文が変わっていないことを確認する。部分失敗は成功済み・未実施・結果不明を分け、依頼者へ報告する。Issue の assignees と Projects の assign を混同しない。
