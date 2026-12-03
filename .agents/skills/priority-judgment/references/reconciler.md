# 照合者の手順

SKILL.md で照合者と見極めたシグマは、次の手順で進める。

1. 材料を揃える。先行答案は `~/workspace/image-to-3d-app/judgments/` の封印ファイル、ハッシュは同ディレクトリの ledger、後続答案は Codex チャットの返信から用意する。共通入力の版も確認する。
2. `shasum -a 256 <答案ファイル>` で封印ファイルのハッシュを再計算し、依頼前に ledger に記録したハッシュと照合する。
3. SKILL.md の止まる条件を確認する。先行固定が確認できない、答案が1つしかない、共通入力が途中で変わった場合は、照合や最終更新をせず個人判定までで止める。
4. SKILL.md の照合規則と集計に従って帯を決める。PO が自分で設定した優先度は上書きせず、結果が異なれば PO のレビューに上げる。
5. 出力を対象 Issue に記録する。シグマ側の `gh_projects.py` の `rest` で `/repos/M0G3K0/image-to-3d-app/issues/<番号>/comments` に POST する。
6. ボードの優先度は Projects の GraphQL `updateProjectV2ItemFieldValue` で更新する。対象アイテム ID はボードのアイテム一覧から対象 Issue に対応するものを取得する。使う ID は次のとおり。
   - プロジェクト：`PVT_kwHOCch3Ac4BuKcB`
   - 優先度フィールド：`PVTSSF_lAHOCch3Ac4BuKcBzhsQVcs`
   - 選択肢：high=`dd6a70f1`、mid=`320ed5eb`、low=`96ede6b7`
7. 記録や更新ができない場合は、未実施と理由を残す。

## Issue への記録

出力本文を次の形式の JSON ファイルに保存する。

```json
{"body": "<出力の本文>"}
```

`<番号>` と `<ペイロードファイル>` を置き換え、次を実行する。`--data` は使わず、ファイルパスを位置引数で渡す。結果は `status` と `body` を持つ JSON で返る。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

## ボードの更新

対象アイテム ID は [先行判定者の手順](leading-judge.md) のページング付きクエリで探す。リポジトリ名と Issue 番号の両方を確認する。

次の mutation をクエリファイルに保存し、`<対象アイテムID>` と `<選択肢ID>` を実際の値に置き換える。選択肢 ID は上記の high・mid・low の値を使う。

```graphql
mutation {
  updateProjectV2ItemFieldValue(input: {
    projectId: "PVT_kwHOCch3Ac4BuKcB"
    itemId: "<対象アイテムID>"
    fieldId: "PVTSSF_lAHOCch3Ac4BuKcBzhsQVcs"
    value: { singleSelectOptionId: "<選択肢ID>" }
  }) {
    projectV2Item { id }
  }
}
```

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py graphql <クエリファイル>
```

GraphQL の結果はトップレベルの `data` に入る。エラーや更新結果を確認できない場合は更新済みと扱わず、未実施と理由を残す。
