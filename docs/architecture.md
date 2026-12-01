# アプリケーションの構造

この文書は、アプリケーションの構造を書き下したものである。

## 全体像

### バックエンド

- パスは `backend/` である。
- HTTP の要求は、コントローラからユースケースへ渡る。
- ユースケースはドメインの操作とリポジトリを使う。
- リポジトリの実装は DB とやり取りする。
- 応答はユースケースからコントローラを経て返す。

プレゼンテーション層は HTTP の入出力を扱う。
アプリケーション層は操作の流れを調整する。
ドメイン層は業務の概念と規則を表す。
インフラ層は保存などの技術を使って契約を実装する。
呼び出し順とコードの依存方向は異なる場合がある。
インフラ層はリポジトリの契約に依存する。

### フロントエンド

- パスは `frontend/` である。
- 利用者の操作はコンポーネントが受け取る。
- 画面の状態を更新し、必要な要求をリポジトリから送る。
- 応答は通信用モデルから画面で使う状態へ変換する。
- コンポーネントは状態に応じて結果を表示する。

コンポーネントは表示と入力を扱う。
画面の状態は入力中や読み込み中などの状態を表す。
リポジトリは API の通信と応答の取得を扱う。
通信用モデルと画面用モデルは、それぞれの意味を表す。
機能ごとに関連する要素の場所を追えるようにする。

表示と入力は、状態とモデルを使って操作と表示をつなぐ。
通信は、HTTP を介してバックエンドのプレゼンテーション層につながる。
プレゼンテーション層はアプリケーション層を呼び出す。
アプリケーション層はドメイン層の操作と保存の契約を使う。
インフラ層はその契約を実装し、DB とやり取りする。

## 代表的なデータフロー

名前を変更する要求を例に、要素と受け渡すものを示す。
具体的な URL や型名は、この図の説明用である。

```mermaid
sequenceDiagram
    actor U as 利用者
    participant C as コンポーネント
    participant S as 画面の状態
    participant FR as FE リポジトリ
    participant CT as コントローラ
    participant UC as ユースケース
    participant D as 集約
    participant DR as リポジトリの契約
    participant RI as リポジトリの実装
    participant DB as DB
    U->>C: 名前を入力して保存
    C->>S: 入力と送信中の状態を設定
    C->>FR: ID と名前を渡す
    FR->>CT: HTTP PUT と JSON 要求
    CT->>UC: 入力値を渡す
    UC->>DR: ID で取得
    DR->>RI: 契約の実装を呼ぶ
    RI->>DB: SELECT
    DB-->>RI: 行
    RI-->>UC: 集約
    UC->>D: 名前変更を依頼
    D-->>UC: 変更後の集約
    UC->>DR: 名前の保存を依頼
    DR->>RI: 契約の実装を呼ぶ
    RI->>DB: 条件に合う行を更新
    DB-->>RI: 更新結果
    RI-->>UC: 更新結果
    UC-->>CT: 出力
    CT-->>FR: JSON 応答
    FR-->>C: 通信用モデル
    C->>S: 画面用の状態に変換
    C-->>U: 結果を表示
```

リポジトリの契約を介する矢印は、呼び出しの依存先を表す。
実行時は契約を実装したインフラが DB を操作する。
保存方法や画面の状態の置き方は、操作ごとに異なる。
認証・認可をどこで行うかは、この図では決めていない。

## バックエンド

### プレゼンテーション層

HTTP の形式とアプリケーションの操作をつなぐ。
業務ルールを HTTP の検証だけに置かない。

#### リクエスト（request）

責務：HTTP の入力を受け取る。

注意点：HTTP の型をドメインに渡さない。

例：名前を受ける `RenameRequest`。

#### コントローラ（controller）

責務：入力を受け、ユースケースを呼ぶ。

注意点：SQL と業務判断を置かない。

例：`renameUseCase.execute(id, request.name)`。

#### 入力（input）

責務：ユースケースへ渡す値を表す。

注意点：HTTP の形式と業務上の値を区別する。

例：変更後の `name`。

#### 出力（output）

責務：操作の結果を表す。

注意点：HTTP 応答そのものと区別する。

例：更新後の `result`。

#### レスポンス（response）

責務：結果を HTTP の応答に変換する。

注意点：業務の型をそのまま契約にしない。

例：`RenameResponse(result.id, result.name)`。


#### この層の実装例

```kotlin
data class RenameRequest(val name: String)
data class RenameResponse(val id: String, val name: String)

fun rename(id: String, request: RenameRequest): RenameResponse {
    val result = renameUseCase.execute(id, request.name)
    return RenameResponse(result.id.toString(), result.name)
}
```

このコードは変換の例であり、認証やエラー変換は省いている。
認証・認可の配置は対象の要求に応じて決める。

### アプリケーション層

一つの操作の順序、取得と保存、トランザクションを調整する。
HTTP や SQL の型を操作の契約に持ち込まない。

#### ユースケース

責務：取得、ドメイン操作、保存を調整する。

注意点：業務規則の実装を重複させない。

例：`item.rename(name)`。

#### 入力（input）

責務：操作に必要な値を表す。

注意点：HTTP 固有の型に依存しない。

例：`id: ItemId, name: String`。

#### 出力（output）

責務：操作結果を呼び出し元に返す。

注意点：HTTP のステータスに依存しない。

例：更新後の `Item`。

#### トランザクション

責務：一体として成功・失敗させる範囲を定める。

注意点：境界と競合時の保護を確認する。

例：Spring の `@Transactional`。


#### この層の実装例

```kotlin
fun rename(id: ItemId, name: String): Item {
    val item = items.findById(id) ?: throw ItemNotFound(id)
    val renamed = item.rename(name)
    return items.updateName(renamed.id, renamed.name)
}
```

部分更新で別の変更を上書きしない場合もある。
競合時に守る条件は、操作と保存契約の両方で確認する。

### ドメイン層

業務の概念、状態、操作と不変条件を表す。
HTTP、画面、Spring の Web 型、jOOQ、DB に依存しない。

#### ユビキタス言語

責務：利用者と開発者が文脈内で言葉を共有する。

注意点：別の文脈で意味が変わる場合は混ぜない。

例：項目と名前。

#### 境界づけられたコンテキスト

責務：モデルと言葉の意味が一貫する範囲を示す。

注意点：一つの文脈で足りるなら分割しない。

例：同じ名前の意味が変わる境界。

#### エンティティ

責務：同一性で追う対象を表す。

注意点：属性が変わっても同じ対象である。

例：`Item(id, name)`。

#### 値オブジェクト

責務：同一性を持たず、値で決まるものを表す。

注意点：値として扱うことと専用型を作る判断は別である。

例：`Money(100, "JPY")`。

#### 集約・集約ルート

責務：即時に守る条件とその操作の境界を表す。

注意点：内部への独立更新で規則を迂回させない。

例：`item.rename(name)`。

集約は即時に守る不変条件から境界を決める。
不要に大きくせず、競合と性能への影響を確かめる。
別の集約は ID で参照することを基本とする。
内部状態を直接変更すると、整合性の責任が曖昧になるためである。
集約をまたぐ更新では、即時の整合性が必要かを確認する。
結果整合性を選ぶ場合は、遅れ・失敗・再試行も扱う。
例外を選ぶ場合は、理由と競合・性能への影響を示す。
集約の操作を通すことは、毎回の全体保存を意味しない。
条件付き更新や削除も DB 上の原子的な保護として使える。

#### リポジトリの契約

責務：集約ルートの取得・保存の窓口を表す。

注意点：保存技術を含めず、内部要素を直接更新させない。

例：`items.findById(id)`。

#### ドメインサービス

責務：特定のエンティティや値に属さない業務操作を表す。

注意点：処理順や保存の調整は担わない。

例：`policy.canTransfer(source, destination)`。

#### ファクトリ

責務：複雑な生成・再構成をまとめる。

注意点：単純な生成なら設けなくてよい。

例：`orderFactory.create(lines)`。


#### この層の実装例

```kotlin
/**
 * 項目の名前を管理する集約。名前は空にできない。
 * @property id 項目を識別する ID
 * @property name 項目の名前
 */
data class Item(val id: ItemId, val name: String) {
    init { require(name.isNotBlank()) }
    fun rename(name: String): Item = copy(name = name)
}

interface ItemRepository {
    fun findById(id: ItemId): Item?
    fun updateName(id: ItemId, name: String): Item
}
```

例の `ItemId` は項目の同一性を表す型である。
名前の検証は再構成時と変更時の両方で通る。

### インフラ層

保存の契約を jOOQ と PostgreSQL を使って実装する。
技術の詳細を呼び出し元に漏らさない。

#### リポジトリ実装

責務：内側の取得・保存契約を実装する。

注意点：戻り値と失敗条件を契約と一致させる。

例：`class JooqItemRepository : ItemRepository`。

#### データベース（DB）

責務：データと、DB に委ねた制約を保つ。

注意点：アプリ側の条件が DB だけで守られるとは限らない。

例：`WHERE id = ? AND completed = false`。

#### マイグレーション

責務：DB の構造を変更する。

注意点：既存データへの影響と適用順序を確かめる。

例：`ALTER TABLE items ADD COLUMN name text`。


#### この層の実装例

```kotlin
class JooqItemRepository(private val db: DSLContext) : ItemRepository {
    override fun findById(id: ItemId): Item? = findItemRow(db, id)
    override fun updateName(id: ItemId, name: String): Item = updateItemName(db, id, name)
}
```

例の関数は DB の行とドメインの型を変換する。
契約と実装は、結果と失敗の意味を一致させる。

## フロントエンド

### 表示と入力

表示と入力を扱い、利用者の操作を受け取る。
通信と状態が複雑な場合は、責務に沿って分ける。

#### テンプレート

責務：状態に応じた表示と入力を表す。

注意点：失敗を空の一覧と混同しない。

例：`@if (loading())` で表示する。

#### コンポーネント

責務：入力と操作を受け、画面の状態を更新する。

注意点：業務や通信の詳細を抱え込みすぎない。

例：`save()` で保存を依頼する。

#### 機能の境界

責務：関連する画面と処理の場所を分かりやすくする。

注意点：ファイルの分割自体を目的にしない。

例：一つの機能に画面と通信をまとめる。


#### この層の実装例

```ts
save(): void {
  const draft = this.name;
  this.state.set({ kind: 'saving', draft });
  this.repository.rename(this.id, draft).subscribe({
    next: (item) => this.state.set({ kind: 'saved', item }),
    error: () => this.state.set({ kind: 'unconfirmed', draft }),
  });
}
```

この例は保存状態の区別を示す。
送信中の入力変更や応答順の扱いは、操作に応じて決める。

### 状態とモデル

サーバーから得た情報と、画面だけの状態を区別する。
未確認の結果を確定したように表示しない。

#### 通信用モデル

責務：API の要求・応答の形式を表す。

注意点：画面だけの状態を入れない。

例：`ItemResponse` で ID と名前を受け取る。

#### 画面用モデル

責務：表示や編集に必要な状態を表す。

注意点：同じ値の複数の所有先を作りすぎない。

例：`draft` に編集内容を保持する。

#### 状態と遷移

責務：読み込み、空、送信、失敗を区別する。

注意点：結果不明を確定した失敗と混同しない。

例：`kind: 'unconfirmed'` で再取得を促す。

#### 入力検証

責務：利用者が早く修正できるようにする。

注意点：サーバーと意味を揃え、画面だけで守らない。

例：`name.trim().length` で空を調べる。


#### この層の実装例

```ts
type ItemResponse = { id: string; name: string };
type EditorState =
  | { kind: 'editing'; draft: string }
  | { kind: 'saving'; draft: string }
  | { kind: 'saved'; item: ItemResponse }
  | { kind: 'unconfirmed'; draft: string };
```

通信と画面の型は、形が似ているだけで共通化しない。
失敗時は利用者の入力をどう保つか決める。

### 通信

API への要求と応答の取得を扱う。
共有や通信の複雑さに応じて分離する。
単純な場合に独立したクラスを強制しない。

#### フロントエンドのリポジトリ

責務：通信先と要求・応答を扱う。

注意点：DB を直接操作せず、画面用の状態を持ち込まない。

例：`http.put()` で名前変更を送る。

#### 変換

責務：通信用モデルと画面で使う値をつなぐ。

注意点：互いの意味と欠損の扱いを明確にする。

例：`draft: response.name`。

#### エラー

責務：通信失敗や競合を呼び出し側へ伝える。

注意点：不明な結果を成功や空として返さない。

例：`status === 409` の後に再取得する。


#### この層の実装例

```ts
rename(id: string, name: string): Observable<ItemResponse> {
  return this.http.put<ItemResponse>(`/api/items/${id}/name`, { name });
}
```

画面とサーバーで、同じ入力規則の意味を揃える。
画面から送られない要求もサーバーで検証する。
