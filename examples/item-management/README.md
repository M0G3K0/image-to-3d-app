# 項目管理の Example

## これはなに

このテンプレートを使ってアプリを作るときの見本の一つ。
画面から DB までのコードと構造を参照できる。

## 含むもの

- 画面、API、ドメイン、DB をつなぐ実装。
- ドメイン、画面、HTTP と DB のテスト。

## 含まないもの

- 認証・認可。実データを扱う公開アプリには使わない。
- ブラウザから DB までを通す自動 E2E テスト。
- 複数の集約間の参照や結果整合性の実装。

## 参考にする点

- ドメインの型と操作：[Note.kt](backend/src/main/kotlin/dev/template/app/domain/Note.kt)。項目の同一性と名前・完了状態の操作を読む。
- 操作の流れ：[NoteService.kt](backend/src/main/kotlin/dev/template/app/application/NoteService.kt)。ドメインの操作と保存をつなぐ処理を読む。
- 保存の契約と実装：[Note.kt](backend/src/main/kotlin/dev/template/app/domain/Note.kt) と [JooqNoteRepository.kt](backend/src/main/kotlin/dev/template/app/infrastructure/JooqNoteRepository.kt)。部分更新と条件付き削除を読む。
- HTTP の入出力：[NoteController.kt](backend/src/main/kotlin/dev/template/app/presentation/NoteController.kt)。要求と応答の変換を読む。
- DB の構造と変更：[migration](backend/src/main/resources/db/migration/)。テーブルの作成と変更の分け方を読む。
- ドメインのテスト：[NoteTest.kt](backend/src/test/kotlin/dev/template/app/domain/NoteTest.kt)。型の操作と条件の確認を読む。
- DB を通すテスト：[AppApplicationTests.kt](backend/src/test/kotlin/dev/template/app/AppApplicationTests.kt)。HTTP、保存、競合の確認を読む。
- 画面の操作と通信：[app.ts](frontend/src/app/app.ts)、[app.html](frontend/src/app/app.html)。状態と表示のつながりを読む。
- 画面のテスト：[app.spec.ts](frontend/src/app/app.spec.ts)。HTTP の代役を使った操作と表示の確認を読む。

## 起動方法

Node 24、Java 21、Docker Compose を使う。
各ステップは、リポジトリのルートから実行する。
バックエンドと画面は、それぞれ別のターミナルで起動する。

1. `cd examples/item-management && docker compose up -d` で DB を起動する。
   DB の接続先は `localhost:5433` である。
2. `cd examples/item-management/backend && bash gradlew bootRun` で API を起動する。
   API の接続先は `http://localhost:8081` である。
3. `cd examples/item-management/frontend && npm ci && npm start` で画面を起動する。
   `http://localhost:4201` を開く。画面からの API 要求は `8081` に転送される。

## テストの起動

各コマンドは、リポジトリのルートから実行する。
バックエンドの結合テストには Docker が必要である。

- `cd examples/item-management/backend && bash gradlew test`
- `cd examples/item-management/frontend && npm test -- --watch=false`
