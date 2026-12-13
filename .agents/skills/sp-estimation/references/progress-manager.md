# 進行管理担当の記録と更新

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

Issue の記録・ボード操作は進行管理担当が行う。Projects の読み取りは[共通の取得手順](../../issue-preparation/references/project-reading.md)に従い、ページングしてリポジトリ名と Issue 番号が一致するアイテムを探し、アイテム ID と現在の SP を控える。

根拠または保留の出力を `{"body":"<出力本文>"}` の JSON ファイルに保存し、対象番号とファイルパスを置き換えて投稿する。PO 起票の本文は編集しない。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

REST の結果は `status` と `body` を持つ JSON である。投稿結果を確認し、失敗や結果不明なら未実施として残す。分割案の記録と子 Issue の起票は区別し、実際に起票した場合は相互リンクと依存を確認する。

確定した SP を更新する前に、共通の取得手順で Projects のフィールド名・型を読み、SP が数値フィールドであることを確認する。対象アイテム ID と SP のフィールド ID が不明、または数値フィールドでない場合は更新を止める。次の mutation を使う場合は、認可された書き込み手順に従う。更新後の読み戻しも共通の取得手順で行う。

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

更新後は共通の取得手順で値を読み戻す。エラー・結果不明・読み戻しの不一致は更新済みと扱わず、記録と更新の成功範囲、未実施と理由を残す。材料不足や分割不能なら既存フィールドの状態を記録し、数値を新たに設定しない。
