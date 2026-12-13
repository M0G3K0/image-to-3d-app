# 進行管理担当の操作

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

進行管理担当が受注者として実行する場合に使う。実装担当が受注者の場合は[受注者の手順](receiver.md)から 実装担当の手順へ進み、進行管理担当は[依頼者の手順](requester.md)に従う。

Projects の読み取りは [Projects の取得手順](project-reading.md) に従う。Issue 本文とコメントは以下の Issue 操作手順で取得し、対象 Issue と Projects の値を読み戻す。

## 新しい Issue を起票する

1. リポジトリの Issue を全ページ確認し、同じ目的の Issue がないか調べる。Issue 一覧に PR が含まれる場合は除く。

   ```bash
   python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET '/repos/M0G3K0/image-to-3d-app/issues?state=all&per_page=100&page=<ページ番号>'
   ```

2. 依頼で分かっている目的・前提・未決事項を本文に書く。決まっていない仕様や理由は補わない。起票内容を `{"title":"<題名>","body":"<本文>"}` の JSON ファイルに保存する。
3. 作成を一度だけ実行し、応答の `status`・番号・URL を確認する。結果が不明なら再起票せず、Issue を検索して既存の結果を特定する。

   ```bash
   python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues <起票ペイロードファイル>
   ```

4. Issue を取得して本文を読み戻す。新規 Issue は Auto-add の `is:issue` により Projects に追加されるため、共通の Projects 取得手順で一覧から登録を確認する。登録されていない場合だけ、対象 Issue の node ID を確認し、認可された Projects の書き込み手順で追加する。

   ```graphql
   mutation {
     addProjectV2ItemById(input: {
       projectId: "PVT_kwHOCch3Ac4BuKcB"
       contentId: "<IssueノードID>"
     }) { item { id } }
   }
   ```

起票または Projects 登録のどちらかが失敗・結果不明の場合は、完了とせず成功済み・未実施・再開に必要な情報を残す。Issue ができたら共通手順の準備を続け、最終的に Issue と Projects を読み戻す。

準備結果は `{"body":"<準備結果>"}` の JSON ファイルを作り、対象番号とファイルパスを置き換えて投稿する。PO 起票の本文では、「現在の確定事項」ブロックと `## 着手順の入力` 節だけを追加・更新し、その他の本文は編集しない。確定した背景・目的・DoDは本文のブロックに含め、決定コメントは根拠として参照する。入力節がない場合は本文末尾へ追加し、既存節がある場合は次の `## ` 見出しまでの範囲だけを置き換える。重複や境界の曖昧さを解消できなければ本文を更新せず、更新失敗として報告する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

REST の結果の `status` と `body` を確認する。

## 本文先頭の現在の確定事項を更新する

準備の記録とボード更新の後、対象番号を置き換えて Issue を取得する。結果の `status` と `body` を確認し、Issue の本文と更新時点を控える。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<番号>
```

同じ処理の準備記録、確認済みの背景・目的・DoDと読み戻したボード値から SKILL.md の固定形の「現在の確定事項」ブロックを生成する。背景・目的・DoDは本文に記し、根拠となる決定コメントがあれば参照先を添える。既存ブロックがあればその部分だけを置き換え、なければ本文先頭に追加する。ブロックの範囲が判別できない場合は本文を推測で削らず、更新失敗として止める。元の本文の残りはそのまま保持する。

更新直前に Issue を再取得し、控えた本文や更新時点から変わっていれば、最新の本文と記録・ボードを読み直して組み立て直す。組み立てた本文を `{"body":"<ブロックと保持した本文>"}` の JSON ファイルに保存し、対象番号とファイルパスを置き換えて PATCH する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest PATCH /repos/M0G3K0/image-to-3d-app/issues/<番号> <ペイロードファイル>
```

結果の `status` と `body` を確認し、さらに GET で本文を読み戻す。ブロックが準備記録・ボードと一致し、ブロック以外の本文が変更前と同じことを確認する。失敗・不一致・確認不能なら更新失敗として、成功済みの操作と再開に必要な情報を残す。再取得は競合を減らすが排他を保証しない。

## 分割時の起票

分割が決まった場合、子の目的・条件・依存を `{"title":"<題名>","body":"<本文>"}` の JSON ファイルに保存して起票する。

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
