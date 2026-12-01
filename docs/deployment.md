# デプロイと検証

AngularをVercel、KotlinをRender、PostgreSQLをNeonへ配置する構成である。プランやサービス仕様は変わる可能性がある。

## 準備

- NeonにPostgreSQLを作成し、接続先・ユーザー名・パスワードを確認する。接続情報はコミットしない。
- Renderにイメージを使うWeb Serviceを用意する。プランは必要に応じて選ぶ。
- 非公開GHCRイメージを使う場合、Renderのレジストリ認証にGitHubの読み取り用トークンを登録する。
- GitHub ActionsがGHCRへ書き込み、パッケージの古いバージョンを削除できる権限を用意する。
- Renderの環境変数に `DB_URL`（`jdbc:postgresql://HOST/DB?sslmode=require`）、`DB_USER`、`DB_PASSWORD` を設定する。認証情報はRenderの環境変数にのみ渡し、ファイルやログに書かない。
- Vercelにフロントエンドをデプロイする。対象のアプリにあるフロントエンドのディレクトリをビルド対象にする。`vercel.json` のAPI転送先をそのアプリのRender URLへ変更する。

画面の表示と、アプリが提供する代表的な操作を確認する。テンプレートの初期状態には認証・認可がない。**RenderのAPIはインターネットからアクセス可能である。** 実際の個人情報や重要データを入れず、公開アプリでは認証・認可とデータ分離を設計する。

## 検証用環境の運用

検証時にはRenderのFree、NeonのFree、VercelのHobbyを使用した。Renderは非アクセス時に休止し、起動に時間を要する場合がある。Renderの自動デプロイをオフにしており、関連する設定や依存を変更した場合に必要に応じて再デプロイする。Vercelの今回の検証はCLIによる手動デプロイである。Git連携による自動デプロイは検証していない。

無料枠は他のアプリと共有される項目がある。特にRenderの稼働時間・ビルド時間・転送量を確認する。DBを他のサービスに移すときは接続先変更のほか、データ移行やバックアップが必要である。

## 手動デプロイ

GitHub Actions の「Deploy example」を手動実行する。`target` には `deploy.json` を含むアプリのパスを指定する。ルートのアプリは `.` を指定する。`ref` にはブランチ・タグ・コミットを指定する。既定は `main` である。

アプリのコードは指定した `ref` から取得する。デプロイ先の設定は、実行したワークフローのリビジョンにある `target/deploy.json` から読む。これにより、設定のない古いブランチもデプロイできる。設定がなければエラーにする。

GitHub Actions で指定コミットのバックエンドをDockerイメージにビルドし、GHCRへpushする。
Renderにはイメージのdigestを渡し、`live` になるまで最大15分待つ。
稼働したdigestが指定と違えば失敗する。Renderではソースをビルドしない。
Vercelは同じコミットのフロントを一時コピーからプレビューへデプロイする。
APIの転送先は一時コピーに設定する。

GitHub Secrets には共通の `RENDER_API_TOKEN` と `VERCEL_TOKEN` を登録する。アプリごとの値は `deploy.json` に置き、GitHub の変数は使わない。

Secret の前後の空白と改行は使用前に除く。内部に空白や制御文字などが残る場合は、値を表示せず名前を示して失敗する。

| 項目 | 用途 |
| --- | --- |
| `render_service_id` | 対象の Render サービス ID |
| `render_url` | Render API が返すサービスの HTTPS URL |
| `render_registry_credential_id` | 必要な場合、Renderに登録したGHCR読み取り用のレジストリ認証ID |
| `render_registry_credential_name` | IDの代わりに指定する場合、Renderに登録した認証の名前 |
| `vercel_org_id` | Vercel の組織 ID |
| `vercel_project_id` | 対象の Vercel プロジェクト ID |
| `dedicated_test_db` | 検証専用 DB の場合のみ `true` |
| `bypass_secret_name` | 必要な場合、Vercel の自動化用バイパスを保存した GitHub Secret の名前 |
| `verification` | API・見出し・書き込み確認の内容 |

新しいアプリではサービスを作成し、アプリのディレクトリに `deploy.json` を置く。確認内容は後述の項目に従って設定する。ワークフローの変更は不要である。`REPLACE_` で始まる値は仮の値であり、設定を埋めるまではデプロイしない。

`verification` には読み取り用の `api_path` と画面の `heading` を指定する。専用 DB で書き込みを確認する場合は、`create`、`steps`、`cleanup` も指定する。各操作の `method` は GET・POST・DELETE、`path` は `/api/` 配下にする。`capture` で応答から値を保存し、後続のパスや値で `$id` などとして参照できる。`contains` は一覧内の項目、`equals` は応答の値を確認する。操作後の一覧に対象がないことは `verify_absent`、対象があることは `verify_contains` と `contains_after` で確かめる。

GHCRのパッケージ名はリポジトリ名とRenderサービスIDから決まる。
非公開パッケージは、Renderに登録した認証でGHCRから読み取れる必要がある。
既存サービスのイメージ設定が対象と異なる場合、認証IDか名前があればRender APIで切り替える。
名前を指定した場合、同じワークスペースで一致するGitHubの認証を一つに特定する。
IDと名前のどちらもない場合は切り替えず、設定が必要なイメージ名を表示して失敗する。
RenderにはDB接続情報を設定し、自動デプロイをオフにする。
VercelのプレビューはCIのブラウザから閲覧できるようにする。

Vercel の Deployment Protection を使う場合は、プロジェクトごとに自動化用バイパスシークレットを用意する。その値を GitHub Secrets に登録し、名前を `bypass_secret_name` に指定する。指定した名前の Secret がなければ、デプロイ前に失敗する。項目を省略したアプリではバイパスを使わない。

API、画面の HTML、画面経由の API、Chromium の見出しを確認する。`dedicated_test_db` が `true` の場合だけ、設定に従って書き込みと後片付けを行う。後片付けでデータを完全に消せない場合は、確認用データが残る。実データを扱う DB では書き込み確認を有効にしない。

書き込みの通信結果が不明な場合、後片付けできないデータも残り得る。ログに記録した確認用の名前でデータを確認する。失敗時はサマリーで工程を確認し、詳細はその工程のログを見る。再試行前に Render の状態と残ったテストデータを確認する。

検証に成功した後、Renderの設定参照を稼働中のdigestに更新して確認する。
その後、そのアプリのGHCRでは稼働中のdigestだけを残し、古いバージョンを削除する。
検証が失敗した場合は、稼働中のイメージを消さないため整理しない。
複数アプリの最新イメージや一時的に残る旧版が無料枠を超える可能性がある。
容量と削除失敗はGitHub Packagesで確認する。

この手順は手動実行だけであり、定期的なアクセスは行わない。確認後はサービスの休止に任せる。ただし外部からのアクセスでも起動し得る。無料枠の時間、ビルド、転送量は各サービスの現在の条件を確認する。
