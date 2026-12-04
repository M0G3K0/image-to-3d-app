# 先行判定者の手順

SKILL.md で先行判定者と見極めたシグマは、次の手順で進める。

1. 開始・再開時に SKILL.md とこの手順、入力チェックリストを読み、`git rev-parse HEAD` のコミット ID とファイルパスを実行記録に残す。手順メモと違えばスキルを優先し、不備があれば影響を返して止まる。
2. 共通入力を集める。シグマ側の補助コマンド `gh_projects.py` の `rest` で、次を GET する。
   - `/repos/M0G3K0/image-to-3d-app/issues/<番号>`
   - `/repos/M0G3K0/image-to-3d-app/issues/<番号>/comments`
3. Projects の GraphQL で対象アイテムの Status・SP・スプリントを読む。依存は [依存の記録と取得](dependencies.md) に従って調べる。旧 priority と PO コメントは判定材料から除く。取得できない情報は不明として残す。共通入力の版と判定窓を固定する。旧 priority・PO コメントと先行答案を除いたチェックリストを同じ版の共通入力として後続へ渡す。
4. SKILL.md の「個人判定」と段階定義に従って判定する。
5. 対象 Issue 番号と共通入力の版を明記し、シグマと PO のチャットに [パネル形式](#パネル形式) で個人判定を投稿して封印する。Codex から見えない会話を使い、原則としてメインチャットに投稿する。後続への依頼前に投稿を終える。
6. SKILL.md の固定文を入力だけで埋め、ブラウザで Codex チャット「I2Mアプリを作る」に送信する。
7. 後続の答案がチャットに返るまで、最終判定とボード更新をしない。

## パネル形式

シグマ側のチャットの表示機能を使う。この節を封印と照合結果のパネル仕様の正本とする。1件ごとに同じ形のパネルを作り、複数件なら縦に並べる。

- 見出しは `#<番号> <タイトル> → <個人判定／確定> <帯>` とする。照合結果は続けて `（シグマ <帯> / Codex <帯>）` を示す。
- 影響 / いつ困るか / 回避策はあるか / 後続が止まるか / 気づけるかをこの順にチップ状に並べる。判定値 high は強調し、low は弱くし、未確認はそれと分かる見た目にする。
- 最後に1行で、封印は帯の理由、照合結果は理由・照合メモを示す。
- 材料不足なら見出しの帯を `材料不足（保留）` とし、足りない材料と、次に動く人・契機を最後の1行に示す。
- パネルやカードの中で他の Issue に触れる場合は、`#<番号>「<タイトル>」` と番号とタイトルを併記する。

判定値と根拠は SKILL.md の「個人判定」・入力チェックリストに従う。パネルを Codex への固定文に混ぜず、先行答案の非公開を保つ。

### PO 向けの表示言葉

パネルでは判定値をそのまま見せず、次の短い言葉で表示する。これは表示だけの変換であり、判定の項目名・段階・集計・照合には適用しない。

| 判定項目 | 表示名 | high | mid | low |
| --- | --- | --- | --- | --- |
| 影響 | 影響 | 大 | 中 | 小 |
| いつ困るか | いつ困るか | 今週何度も | 今週1回 | 今週なし |
| 回避策 | 回避策はあるか | なし | 一部ある | ある |
| 波及 | 後続が止まるか | 確認した件数 | 確認した件数 | 確認した件数 |
| 検出 | 気づけるか | 気づけない | 後から | その場 |

具体的な時期が言える場合、いつ困るかは「今すぐ」「N日後」「N週間後」などに置き換えてよい。損が連続している場合は「継続中」と表示する。

後続が止まるかは、判定時点で確認した未解消の後続 Issue を重複なく数え、「N件以上（直接D・間接Iを確認）」と表示する。直接と間接に重複する Issue は直接にだけ含める。未起票の作業は Issue 件数に含めず名前を別記する。間接は確認済みの経路だけを数える。内訳はその時点の分類であり、後の調査で変わり得る。後続の不在を確認できた場合だけ「なし」とし、探索不足で確認済みが0件なら「未確認」とする。件数の表示だけで段階を変えない。

曖昧な付け足しや長い文は使わない。未確認は「未確認」、検出の該当なしは「該当なし」と表示する。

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
