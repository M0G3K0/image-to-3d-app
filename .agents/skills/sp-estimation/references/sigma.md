# シグマの記録と更新

## ポーカー方式の進行

1. 対象・目的・DoD・範囲・依存・基準例を、旧 SP と双方の見積もりを除いて共通入力としてまとめ、版を付ける。
2. シグマは SKILL.md に従い個人見積もりと根拠を作る。対象と共通入力の版を添え、Codex から見えず後から編集できないシグマと PO のチャットに投稿して固定する。
3. 固定後、Codex のチャット「I2Mアプリを作る」に以下の依頼を送る。シグマの値や根拠は含めない。

```text
sp-estimation スキルを使い、後続の見積もり担当として個人見積もりしてください。
対象 Issue: <番号>
共通入力の版: <版>
共通入力: <目的・DoD・範囲・依存・基準例。旧 SP と先行見積もりは除く>
対象を見積もり、比較した基準例と作業量・関係箇所・確認調整・不確実さの根拠を返してください。
材料不足や 5 超の見込みは理由とともに返してください。Issue やボードを更新せず、相手の見積もりを求めないでください。
```

4. Codex の見積もりを受けたら先行投稿が依頼より前か確認し、両者の値と根拠を開示する。SKILL.md の照合と出口に従う。値の先読みや固定順序を確認できない場合は独立した見積もりとして扱わず、記録してやり直す。
5. 個人見積もり、照合の根拠、共通入力の版、確定値または PO 判断待ちを Issue に記録する。PO 判断待ち・材料不足・分割検討中は SP を確定せずボードを更新しない。

Issue の記録・ボード操作はシグマが行う。対象と現状は優先度判定スキルの [取得手順](../../priority-judgment/references/leading-judge.md) で確認する。ページングしてリポジトリ名と Issue 番号が一致するアイテムを探し、アイテム ID と現在の SP を控える。

根拠または保留の出力を `{"body":"<出力本文>"}` の JSON ファイルに保存し、対象番号とファイルパスを置き換えて投稿する。PO 起票の本文は編集しない。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

REST の結果は `status` と `body` を持つ JSON である。投稿結果を確認し、失敗や結果不明なら未実施として残す。分割案の記録と子 Issue の起票は区別し、実際に起票した場合は相互リンクと依存を確認する。

確定した SP を更新する前に、次をクエリファイルに保存してフィールド ID と型を確認する。次ページがあれば `after` に `endCursor` を指定する。

```graphql
query {
  node(id: "PVT_kwHOCch3Ac4BuKcB") {
    ... on ProjectV2 {
      fields(first: 100, after: null) {
        pageInfo { hasNextPage endCursor }
        nodes { ... on ProjectV2Field { id name dataType } }
      }
    }
  }
}
```

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py graphql <クエリファイル>
```

トップレベルの `data` から SP の数値フィールド ID を確認する。対象アイテム ID と SP のフィールド ID が不明、または数値フィールドでない場合は更新を止める。次を別のクエリファイルに保存し、値を置き換えて同じ `graphql <クエリファイル>` コマンドで実行する。

```graphql
mutation {
  updateProjectV2ItemFieldValue(input: {
    projectId: "PVT_kwHOCch3Ac4BuKcB"
    itemId: "<対象アイテムID>"
    fieldId: "<SPフィールドID>"
    value: { number: <確定したSP> }
  }) { projectV2Item { id } }
}
```

更新後は取得手順で値を読み戻す。エラー・結果不明・読み戻しの不一致は更新済みと扱わず、記録と更新の成功範囲、未実施と理由を残す。材料不足や分割不能なら既存フィールドの状態を記録し、数値を新たに設定しない。
