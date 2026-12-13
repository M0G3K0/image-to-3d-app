# 進行管理担当の記録手順

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

Issue の記録・ボード操作は進行管理担当が行う。対象の Issue 番号を確認して次を実行する。`<番号>` は実際の番号に置き換える。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<番号>
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments
```

コメントが複数ページなら `?per_page=100&page=2` などで全件を取得する。REST の結果は `status` と `body` を持つ JSON である。参照先も確認し、使った材料の識別情報を控える。

完了条件または保留の出力を `{"body":"<出力本文>"}` という JSON ファイルに保存し、そのファイルを渡す。PO 起票の本文は編集しない。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

レスポンスの `status` と `body` で投稿結果を確認する。失敗や結果不明なら未実施と理由、再開に必要な情報を返す。DoD の記録では SP と着手順の入力を更新しない。
