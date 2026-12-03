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
