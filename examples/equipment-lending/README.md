# 備品貸出の Example

## これはなに

このテンプレートを使ってアプリを作るときの見本の一つ。
画面から DB までのコードと構造を参照できる。

## 含むもの

- 画面、API、ドメイン、DB をつなぐ実装。
- ドメイン、サービス、画面、HTTP と DB のテスト。
- DB の条件付き更新を使った同時操作の保護。

## 含まないもの

- 認証・認可。実データを扱う公開アプリには使わない。
- ブラウザから DB までを通す自動 E2E テスト。

## 参考にする点

- ドメインの型と保存の契約：[Equipment.kt](backend/src/main/kotlin/dev/template/app/domain/Equipment.kt)。同一性と保存の窓口を読む。
- 操作の流れ：[EquipmentService.kt](backend/src/main/kotlin/dev/template/app/application/EquipmentService.kt)。入力の検証と保存をつなぐ処理を読む。
- HTTP の入出力：[EquipmentController.kt](backend/src/main/kotlin/dev/template/app/presentation/EquipmentController.kt)。要求と応答の変換、エラーの扱いを読む。
- 条件付き更新：[JooqEquipmentRepository.kt](backend/src/main/kotlin/dev/template/app/infrastructure/JooqEquipmentRepository.kt)。同時貸出と古い返却を防ぐ条件を読む。
- DB の構造と制約：[V2__equipment.sql](backend/src/main/resources/db/migration/V2__equipment.sql)。マイグレーションと条件の書き方を読む。
- 名前の単体テスト：[EquipmentTest.kt](backend/src/test/kotlin/dev/template/app/domain/EquipmentTest.kt)。名前の検証を DB や HTTP を使わずに確認する。
- サービスの単体テスト：[EquipmentServiceTest.kt](backend/src/test/kotlin/dev/template/app/application/EquipmentServiceTest.kt)。保存の代役を使い、入力と失敗の扱いを確認する。
- HTTP と DB のテスト：[EquipmentApiTest.kt](backend/src/test/kotlin/dev/template/app/EquipmentApiTest.kt)。競合と同時貸出の確認を読む。
- 画面の操作と通信：[app.ts](frontend/src/app/app.ts)、[app.html](frontend/src/app/app.html)。状態と表示のつながりを読む。
- 画面のテスト：[app.spec.ts](frontend/src/app/app.spec.ts)。HTTP の代役を使った操作と表示の確認を読む。

## 名前変更の契約

利用可能な備品の名前は `PUT /api/equipment/{id}/name` に `{"name":"新しい名前"}` を送って変更する。
登録時と同じく前後の空白を除き、1〜200コードポイントを受け付ける。
成功時は保存後の備品を返す。名前が不正なら400、備品がなければ404、貸出中または保存時に貸出と競合した場合は409を返す。
保存時にも貸出状態を確認し、貸出中の名前変更を防ぐ。

## 起動方法

Node 24、Java 21、Docker Compose を使う。
各ステップは、リポジトリのルートから実行する。
バックエンドと画面は、それぞれ別のターミナルで起動する。

1. `cd examples/equipment-lending && docker compose up -d` で DB を起動する。
   DB の接続先は `localhost:5434` である。
2. `cd examples/equipment-lending/backend && bash gradlew bootRun` で API を起動する。
   API の接続先は `http://localhost:8082` である。
3. `cd examples/equipment-lending/frontend && npm ci && npm start` で画面を起動する。
   `http://localhost:4202` を開く。画面からの API 要求は `8082` に転送される。

## テストの起動

各コマンドは、リポジトリのルートから実行する。
バックエンドの結合テストには Docker が必要である。

- `cd examples/equipment-lending/backend && bash gradlew test`
- `cd examples/equipment-lending/frontend && npm test -- --watch=false`
