# GitHub Projects の取得

GitHub Projects の読み取りには、環境の `PROJECTS_PAT` と GitHub 公式リモート MCP `https://api.githubcopilot.com/mcp/` を使う。`projects_list` の `list_project_items` に所有者、Project 番号、必要なフィールド名を渡し、次ページがなくなるまで全件を読む。対象の Issue 番号とリポジトリ名を照合し、取得時点と必要な値を記録する。

フィールドの名前・型・選択肢を読む場合は、同じ MCP の `list_project_fields` を使う。結果が欠ける、対象が見つからない、または取得できない場合は未確認として止め、確認先を報告する。`gh project`、GitHub REST API、別の GraphQL クライアント、保存済みの一覧へ切り替えない。

Issue 本文やコメントの読み書きは、各役割の GitHub 操作手順に従う。この文書は Projects の読み取り方法だけを定める。
