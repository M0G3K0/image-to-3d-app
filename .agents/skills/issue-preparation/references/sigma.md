# シグマの操作

対象 Issue とボードの読み取りは [優先度スキルの取得手順](../../priority-judgment/references/leading-judge.md) を使う。各ページを確認し、Issue 本文・コメント・対象アイテム ID・フィールド値を読み戻す。

準備結果は `{"body":"<準備結果>"}` の JSON ファイルを作り、対象番号とファイルパスを置き換えて投稿する。PO 起票の本文は編集しない。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

REST の結果の `status` と `body` を確認する。分割が決まった場合、子の目的・条件・依存を `{"title":"<題名>","body":"<本文>"}` の JSON ファイルに保存して起票する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues <子のペイロードファイル>
```

成功時は応答の番号と node ID を記録する。結果不明時は再起票の前に既存 Issue を調べ、重複を避ける。親子付けが必要なら対象を確認して次の mutation をクエリファイルに保存し、ID を置き換える。

```graphql
mutation {
  addSubIssue(input: {issueId: "<親のIssueノードID>", subIssueId: "<子のIssueノードID>"}) {
    issue { id }
    subIssue { id number }
  }
}
```

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py graphql <クエリファイル>
```

子が Projects に未登録の場合、子の Issue ノード ID を次に入れてクエリファイルに保存し、上記の `graphql <クエリファイル>` コマンドで登録する。

```graphql
mutation {
  addProjectV2ItemById(input: {projectId: "PVT_kwHOCch3Ac4BuKcB", contentId: "<子のIssueノードID>"}) {
    item { id }
  }
}
```

Issue の相互リンクと必要な依存、親子付け、Projects 登録を読み戻す。登録がない、API が失敗した、または確認できない場合は完了とせず、成功した操作・未実施・次に動く主体と確認契機を残す。必要な追加操作を勝手に成功したと扱わない。
