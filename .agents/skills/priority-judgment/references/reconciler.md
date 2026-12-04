# 照合者の手順

SKILL.md で照合者と見極めたシグマは、次の手順で進める。

1. 開始・再開時に SKILL.md、この手順と入力チェックリストを読み直し、`git rev-parse HEAD` のコミット ID とファイルパスを実行記録に残す。手順メモと食い違えばスキルを優先し、不備があれば影響を返して止まる。
2. 材料を揃える。先行答案はシグマと PO のチャットへの投稿、後続答案は Codex チャットの返信から用意する。共通入力の版も確認する。
3. 先行答案の投稿が後続への依頼より前であることを投稿時刻で確認する。
4. SKILL.md の止まる条件を確認する。先行固定が確認できない、答案が1つしかない、共通入力が途中で変わった場合は、照合や最終更新をせず個人判定までで止める。
5. SKILL.md の照合規則と集計に従って帯を決める。PO が自分で設定した優先度は上書きせず、結果が異なれば PO のレビューに上げる。
6. 出力を対象 Issue に記録する。シグマ側の `gh_projects.py` の `rest` で `/repos/M0G3K0/image-to-3d-app/issues/<番号>/comments` に POST する。
7. [更新前の検証ゲート](#更新前の検証ゲート) を通す。通らない場合は更新しない。
8. ボードの優先度は Projects の GraphQL `updateProjectV2ItemFieldValue` で更新する。対象アイテム ID はボードのアイテム一覧から対象 Issue に対応するものを取得する。使う ID は次のとおり。
   - プロジェクト：`PVT_kwHOCch3Ac4BuKcB`
   - 優先度フィールド：`PVTSSF_lAHOCch3Ac4BuKcBzhsQVcs`
   - 選択肢：high=`dd6a70f1`、mid=`320ed5eb`、low=`96ede6b7`
9. 記録や更新ができない場合は、未実施と理由を残す。

## 更新前の検証ゲート

更新直前に両答案の原文・固定時刻と依頼時刻、入力版・判定窓、各項目の照合結果、PO が設定した値とボードの現在値を読み直し、次を確認する。確認できない項目があれば理由と再開条件を残して更新しない。
各確認に使った答案・投稿・記録の参照先と確認結果を残す。単に「確認済み」と記すだけでは、後から確認できない。

- 独立した2答案があり、同じ対象・共通入力の版・判定窓を使っている。先行答案の投稿が後続への依頼より前である。
- 照合した5項目から集計規則を再計算し、帯が一致する。不明が帯を変え得るなら材料不足として値を更新しない。
- PO が直接設定した値を上書きしない。結果が異なれば PO のレビューへ送る。
- 対象・入力版・スキル版・型・5項目と根拠・集計・更新結果を記録できる。形式の確認は根拠や判断の正しさの検証ではない。

## Issue への記録

Issue 記録の冒頭に `#<番号> 確定: <帯>（シグマ <帯> / Codex <帯>）` を置く。材料不足の場合は `#<番号> 確定: 材料不足（未確認: <項目名>）` とする。その後に項目別の照合と根拠を記す。

更新前に対象・入力版・スキル版・型・5項目と根拠・集計・更新結果（未実施）を Issue に記録する。更新後は同じ対象と入力版を示す追記に成功／失敗／結果不明と読み戻しを記す。途中失敗では未実施と理由を残し、再入時は既存記録とボードを読み直して重複投稿を避ける。記録の形式を満たしても判断内容の正しさは保証されない。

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
