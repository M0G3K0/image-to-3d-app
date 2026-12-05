# シグマの操作

専用 Issue の番号は依頼または既存の正本・記録で確認する。識別できない場合は別の Issue を推測せず保留する。対象 Issue とボードは [優先度判定の取得手順](../../priority-judgment/references/leading-judge.md#共通入力の取得コマンド) に従い、全ページを取得する。Open Issue の一覧もページングする。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET '/repos/M0G3K0/image-to-3d-app/issues?state=open&per_page=100&page=<ページ番号>'
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>/comments
```

REST の `status` と `body` を確認し、結果が空になるまでページを進める。Issue 一覧 API には PR も混ざるため、`pull_request` がある項目は選定候補から除く。コメントも全ページを読む。Projects はリンク先の GraphQL をページングし、対象の Status・priority・assign・スプリントを取得する。Issue の `assignees` と Projects の `assign` は別に読む。対象フィールドや担当が取得できなければ未確認とし、選定に影響する場合は止める。依存先は本文と決着記録を確認し、Closed の理由と成果を照合する。

導出前に、対象 Issue の本文にある [前提・期限の定型記録](ordering.md#入力と正本) と、切替・選定記録の待機回数と、最も長く待つ仕事を選ぶ機会の状態を読む。未記録は関連する資料・決定・切替履歴を調べ、必要に応じて関係者に確認する。確認した結果を前提・期限の定型記録または待機回数と、最も長く待つ仕事を選ぶ機会の記録に書き、読み直してから導出する。未記載を黙って前提なし・期限なし・待機0に変換しない。確認後も原理的に証拠がまだ存在しない場合、記録の不整合が残る場合、循環がある場合は、選択に影響する範囲を未確定として対象・理由・確認先を残す。取得そのものに失敗した場合は選定を止める。対象集合外の前提は充足確認に必要な対象・成果・条件・証拠だけを読み、その Issue の priority や定型記録の有無を導出の条件にしない。導出には Projects の priority を使う。担当は順位には使わず、選定後の更新時に確認する。

選定の記録は、それぞれの Issue に `{"body":"<選定理由と記録>"}` を含む JSON ファイルを用意し、次を実行する。送信結果が不明ならコメント一覧を再取得してから再試行する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

## Projects の Status と assign を更新する

更新前に対象・専用 Issue とボードの最新値を読み直す。対象アイテムの Projects の Status と assign を主手順で更新する。フィールドと選択肢は [SP 見積もりの Projects フィールド取得](../../sp-estimation/references/sigma.md) を参考に `ProjectV2SingleSelectField` の `id name options { id name }` を取得し、Status・In Progress と assign・次の担当（ひかこ／シグマ／Codex）の ID をそれぞれ確認する。

対象アイテム ID と各フィールド・選択肢 ID を確認し、次の mutation を Status と assign のそれぞれに対して実行する。上記リンク先と同じ `graphql <クエリファイル>` を使う。

```graphql
mutation {
  updateProjectV2ItemFieldValue(input: {
    projectId: "PVT_kwHOCch3Ac4BuKcB"
    itemId: "<対象アイテムID>"
    fieldId: "<フィールドID>"
    value: {singleSelectOptionId: "<選択肢ID>"}
  }) { projectV2Item { id } }
}
```

Status は In Progress、assign は次の担当を指定する。片方だけ成功した場合は選定完了とせず、成功範囲と未実施を記録し、再取得して残りを修復する。

Issue assignees の設定が別途必要な場合だけ、対象 Issue と GitHub ユーザーの node ID を確認し、次を実行する。Issue assignees は Projects の assign の代わりにしない。

```graphql
mutation {
  addAssigneesToAssignable(input: {assignableId: "<対象Issue ID>", assigneeIds: ["<担当ユーザーID>"]}) {
    assignable { ... on Issue { id number assignees(first: 100) { nodes { id login } } } }
  }
}
```

ID・型・選択肢や競合状態を確認できなければ操作せず更新失敗とする。更新の前後に対象・専用 Issue とボードを読み直し、Status が In Progress、assign が指定した次の担当であることをそれぞれ読み戻す。必要に応じて更新した Issue assignees も読み戻す。両 Issue の記録、成功範囲と再開条件を確認する。
