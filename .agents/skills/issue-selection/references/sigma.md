# シグマの操作

専用 Issue の番号は依頼または既存の正本・記録で確認する。識別できない場合は別の Issue を推測せず保留する。対象 Issue とボードは [優先度判定の取得手順](../../priority-judgment/references/leading-judge.md#共通入力の取得コマンド) に従い、全ページを取得する。Open Issue の一覧もページングする。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET '/repos/M0G3K0/image-to-3d-app/issues?state=open&per_page=100&page=<ページ番号>'
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>/comments
```

REST の `status` と `body` を確認し、結果が空になるまでページを進める。Issue 一覧 API には PR も混ざるため、`pull_request` がある項目は選定候補から除く。コメントも全ページを読む。Projects はリンク先の GraphQL をページングし、対象の Status・priority・assign・スプリントを取得する。Issue の `assignees` と Projects の `assign` は別に読む。対象フィールドや担当が取得できなければ未確認とし、選定に影響する場合は止める。依存先は本文と決着記録を確認し、Closed の理由と成果を照合する。

導出前に、対象 Issue の本文にある [前提・期限の定型記録](ordering.md#入力と正本) と、切替・選定記録の待機回数・枠の状態を読む。未記録・取得失敗は未確定として対象・理由・確認先を残し、前提なし・期限なし・待機0に変換しない。導出には Projects の priority を使う。担当は順位には使わず、選定後の更新時に確認する。

選定の記録は、それぞれの Issue に `{"body":"<選定理由と記録>"}` を含む JSON ファイルを用意し、次を実行する。送信結果が不明ならコメント一覧を再取得してから再試行する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

必要な場合の Issue assignees と、Projects の assign・Status の更新前に最新値を読み直す。Issue assignees の設定も必要な場合は、対象 Issue の node ID とユーザー node ID を確認し、次をファイルに保存して置き換え、上記リンク先と同じ `graphql <クエリファイル>` で実行する。

```graphql
mutation {
  addAssigneesToAssignable(input: {assignableId: "<対象Issue ID>", assigneeIds: ["<担当ユーザーID>"]}) {
    assignable { ... on Issue { id number assignees(first: 100) { nodes { id login } } } }
  }
}
```

Status は [SP 見積もりの Projects フィールド取得](../../sp-estimation/references/sigma.md) を参考に、`ProjectV2SingleSelectField` の `id name options { id name }` を取得し、Status と In Progress の ID を確認する。対象アイテム ID とともに次をクエリファイルに保存し、同じコマンドで実行する。

```graphql
mutation {
  updateProjectV2ItemFieldValue(input: {
    projectId: "PVT_kwHOCch3Ac4BuKcB"
    itemId: "<対象アイテムID>"
    fieldId: "<StatusフィールドID>"
    value: {singleSelectOptionId: "<In Progress選択肢ID>"}
  }) { projectV2Item { id } }
}
```

同じフィールド取得で Projects の `assign` と、次の担当（ひかこ／シグマ／Codex）の選択肢 ID を確認する。上の mutation の fieldId と singleSelectOptionId を assign と対象の担当に置き換えて実行する。Issue の assignees だけを更新して完了としない。

ID・型・選択肢や競合状態を確認できなければ操作せず更新失敗とする。更新の前後に対象・専用 Issue とボードを読み直し、Status と assign の両方、成功範囲と再開条件を確認する。
