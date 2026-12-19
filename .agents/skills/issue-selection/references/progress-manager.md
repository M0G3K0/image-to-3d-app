# 進行管理担当が受注者の場合の操作

担当名の確認: [プロジェクト運用ルールの担当表](../../../../docs/project-workflow.md#役割と着手手順)。

進行管理担当が受注者として選定を実行する場合に使う。共通の担当範囲と報告は[受注者の手順](receiver.md)に従う。

専用 Issue の番号は依頼または既存の正本・記録で確認する。識別できない場合は別の Issue を推測せず保留する。対象 Issue と Projects の読み取りは[共通の取得手順](../../issue-preparation/references/project-reading.md)に従う。Open Issue の一覧とコメントは Issue 操作手順で全ページ取得する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET '/repos/M0G3K0/image-to-3d-app/issues?state=open&per_page=100&page=<ページ番号>'
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest GET /repos/M0G3K0/image-to-3d-app/issues/<専用Issue番号>/comments
```

REST の `status` と `body` を確認し、結果が空になるまでページを進める。Issue 一覧 API には PR も混ざるため、`pull_request` がある項目は選定候補から除く。コメントも全ページを読む。Projects の Status と着手順の読み取りは共通の取得手順に従う。旧カスタム `assign` は #45 で削除されており、この値の取得・更新を前提にしない。#107 の実物確認では `Assignees` 欄と「次の担当」ビューが残っているが、旧 `assign` の代替とする決定は確認できない。依存先は本文と決着記録を確認し、Closed の理由と成果を照合する。

導出前に、対象 Issue の本文にある [着手順の入力](ordering.md#入力と正本) を読む。未記録は関連資料・決定を調べ、必要に応じて関係者に確認し、結果を本文の `## 着手順の入力` 節へ書いて読み直す。入力には前提・期限・後回しにした影響と時期の根拠・現在も続く余分な作業を含める。一部への影響先は Issue 番号だけでなく、名前付き作業や既存成果物も記録できる。それぞれの停止・やり直しの根拠と時期を確認する。「現在の手間」を「はい」とするには、発生日時・増えた作業・記録先・同じ手順が続く根拠をすべて確認する。節の追加・更新は[導出規則](ordering.md#入力と正本)の範囲に限り、その他の本文は変更しない。未記載を前提なし・期限なし・影響なしに変換しない。判定に必要な事実を得る仕事があれば、その仕事を前提として記録する。確認後も記録の不整合や循環が選択に影響する場合は、対象・理由・確認先を残す。取得そのものに失敗した場合は選定を止める。対象集合外の前提は充足確認に必要な対象・成果・条件・証拠だけを読み、その Issue の着手順の入力や完全性は導出の条件にしない。担当は順位には使わず、選定後の更新時に確認する。

選定の記録は、それぞれの Issue に `{"body":"<選定理由と記録>"}` を含む JSON ファイルを用意し、次を実行する。送信結果が不明ならコメント一覧を再取得してから再試行する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

## 選定結果の記録と読み戻し

選定の記録は、それぞれの Issue に `{"body":"<選定理由と記録>"}` を含む JSON ファイルを用意し、次を実行する。送信結果が不明ならコメント一覧を再取得してから再試行する。

```bash
python3 ~/workspace/custom-connectors/custom.github-projects/bin/gh_projects.py rest POST /repos/M0G3K0/image-to-3d-app/issues/<番号>/comments <ペイロードファイル>
```

選定だけでは Projects の Status を変更しない。対象IssueのStatusをIn Progressへ変更するのは、受注者が開発ワークフローに入って実際に着手するときである。旧カスタム `assign` は #45 の決定で削除済みで、この手順ではProjects上の次担当を更新しない。現在の `Assignees` 欄や「次の担当」ビューをその代替として使う判断も確認できていないため、必要性が生じた場合は推測で運用せずPO判断に上げる。

更新後は対象・専用IssueのコメントとProjectsのStatus・着手順を読み戻す。Statusが選定前から変わっていないこと、選定理由・候補・記録が指定どおりであることを確認する。部分失敗・結果不明は選定完了とせず、成功済み・未実施・再開方法を残す。実際の着手に伴うStatus更新は受注者が開発ワークフローに入るときに行う。
