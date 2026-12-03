# 先行判定者の手順

SKILL.md で先行判定者と見極めたシグマは、次の手順で進める。

1. 共通入力を集める。シグマ側の補助コマンド `gh_projects.py` の `rest` で、次を GET する。
   - `/repos/M0G3K0/image-to-3d-app/issues/<番号>`
   - `/repos/M0G3K0/image-to-3d-app/issues/<番号>/comments`
2. Projects の GraphQL で対象アイテムの Status・SP・スプリントを読む。依存は sub-issues と本文・コメントの依存記述を確認する。旧 priority と PO コメントは判定材料から除く。取得できない情報は不明として残す。共通入力の版と判定窓を固定する。
3. SKILL.md の「個人判定」と段階定義に従って判定する。
4. 答案をリポジトリ外のシグマ側ローカル `~/workspace/image-to-3d-app/judgments/` に保存する。Codex から参照できない場所を使い、ファイル名に対象 Issue 番号と共通入力の版を含める。`shasum -a 256 <答案ファイル>` でハッシュを計算し、ファイル名・ハッシュ・日時を同じディレクトリの ledger に記録する。後続への依頼前にここまで終える。
5. SKILL.md の固定文を入力だけで埋め、ブラウザで Codex チャット「I2Mアプリを作る」に送信する。
6. 後続の答案がチャットに返るまで、最終判定とボード更新をしない。

## 共通入力の取得コマンド

`<番号>` を対象 Issue の番号に置き換える。REST の結果は `status` と `body` を持つ JSON で返る。取得に失敗した場合は不足として扱う。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<番号>
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments
```

コメントは複数ページにわたる場合、`?per_page=100&page=2` のようにページを指定し、全件を取得する。

ボードの値は次の GraphQL をクエリファイルに保存し、そのパスを引数に渡して取得する。初回の `after` は `null` とする。

```graphql
query {
  node(id: "PVT_kwHOCch3Ac4BuKcB") {
    ... on ProjectV2 {
      items(first: 100, after: null) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          content {
            ... on Issue { number repository { nameWithOwner } }
          }
          fieldValues(first: 100) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name
                field { ... on ProjectV2SingleSelectField { name } }
              }
              ... on ProjectV2ItemFieldNumberValue {
                number
                field { ... on ProjectV2Field { name } }
              }
              ... on ProjectV2ItemFieldIterationValue {
                title
                field { ... on ProjectV2IterationField { name } }
              }
            }
          }
        }
      }
    }
  }
}
```

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py graphql <クエリファイル>
```

結果はトップレベルの `data` に入る。`content` のリポジトリ名と Issue 番号が一致するアイテムを探し、その `id` と Status・SP・スプリント・優先度を読む。`hasNextPage` が true なら、次のクエリの `after` に `endCursor` を文字列として指定し、対象が見つかるか全ページを読み終えるまで繰り返す。優先度は取得しても個人判定の材料には含めない。
