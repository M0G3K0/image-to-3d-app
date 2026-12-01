# 新しいアプリの開始

1. GitHubの Use this template から新しいリポジトリを作成してクローンする。ひな形本体ではなく新しいリポジトリで開発する。
2. 新しいチャットで作りたいものを説明し、このリポジトリを開く。AIはルートの AGENTS.md と本書を読む。
3. 用語、振る舞い、API、デザインの方針、認証や保存が必要かを検討し、重要な決定と未決事項を docs/decisions に記録する。
4. frontend と backend でテストを書き、必要な機能を作る。不要な Example はディレクトリごと削除できる。CI は残ったアプリを検査する。

Node 24、Java 21、Docker Compose を使用する。ルートで `docker compose up -d` を実行する。backendでは `./gradlew bootRun` を実行する（Windows: `gradlew.bat bootRun`）。frontendでは `npm ci` と `npm start` を実行する。APIはまだない。スキーマ変更は backend/src/main/resources/db/migration に追加する。
