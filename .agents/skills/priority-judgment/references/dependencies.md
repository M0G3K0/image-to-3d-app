# 依存の記録と取得

Issue 全体の着手待ちは GitHub の blocked-by を正本とする。必須工程待ちは同じ関係として登録せず、対象 Issue のコメントに、提供側と後続の番号・工程・結合対象の組・作業内容・独立部分・根拠・未解消かを記録する。既存の本文・コメント・仕様にある関係も確認し、blocked-by の空欄を依存なしと読まない。

新規 Issue や変更された依存を準備するとき、根拠が確認できた着手待ちだけを登録する。既存 Issue への一括遡及は行わない。登録・取得に失敗した場合は未確認とし、対象と原因、次に動く主体と確認契機を残す。不要になった関係は根拠を確認して削除し、履歴をコメントに残す。結果不明のときは再操作前に読み戻す。

## GitHub の読み取り

後続側の Issue が待つ提供側を blocked-by、提供側が止める Issue を blocking で読む。両方を確認し、各ページを最後まで取得する。次をクエリファイルに保存し、番号を置き換える。最初の `after` は `null`、次ページは `pageInfo.endCursor` を文字列で指定する。片方でも `hasNextPage` が true なら、その接続の次ページを読む。

```graphql
query {
  repository(owner: "M0G3K0", name: "image-to-3d-app") {
    issue(number: <番号>) {
      id number title
      blockedBy(first: 100, after: null) {
        pageInfo { hasNextPage endCursor }
        nodes { id number title state repository { nameWithOwner } }
      }
      blocking(first: 100, after: null) {
        pageInfo { hasNextPage endCursor }
        nodes { id number title state repository { nameWithOwner } }
      }
    }
  }
}
```

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py graphql <クエリファイル>
```

`data`、エラー、リポジトリと Issue 番号を確認する。取得範囲、時点、未確認のページを記録する。間接の後続は、各辺に加えて中間の止まる成果が次の作業に必要なことを確認した経路のみ数える。循環は訪問済み Issue として打ち切る。複数経路の同一 Issue は1件とし、完了・解消済みの関係は未解消の件数に入れない。

## 着手待ちの登録・解除

両 Issue の node ID を読み取りで確認する。後続が待つ提供側を登録する場合、次をクエリファイルに保存し、ID を置き換える。

```graphql
mutation {
  addBlockedBy(input: {issueId: "<後続のIssue ID>", blockingIssueId: "<提供側のIssue ID>"}) {
    issue { id number }
    blockingIssue { id number }
  }
}
```

上記の `graphql <クエリファイル>` コマンドで実行し、エラーと返された ID を確認する。解除は `addBlockedBy` を `removeBlockedBy` に変え、同じ入力と返却項目を使う。実行前に既存関係を読み、登録済みなら重複操作しない。登録・解除後は上記の読み取りで両方向を確認する。判断根拠は Issue のコメントに残す。
