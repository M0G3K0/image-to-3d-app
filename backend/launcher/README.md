# 利用者向けローカル起動

この配布形態は、ビルド済みファイルをまとめたディレクトリです。`start.bat`（Windows）または `start.sh`（macOS / Linux）を1回実行すると、JavaバックエンドがPythonワーカーを起動し、画面を既定のブラウザーで開きます。画面には実際に割り当てられた画面・バックエンドとワーカーの接続先が表示されます。終了は画面の「アプリを終了」から要求します。

必要なのは Java 21 以上、Python 3.12 以上と次のビルド済み成果物です。Node、Gradle、Dockerは起動時に使いません。

```text
配布ディレクトリ/
├── start.bat / start.sh / start.py
├── backend/app.jar
├── frontend/index.html と静的アセット
└── worker/server.py とワーカーモジュール
```

配布用ディレクトリの組み立ては、先に作成した成果物をコピーするだけで、ビルドを実行しません。

```sh
python3 backend/launcher/package_local_app.py \
  --backend-jar backend/build/libs/app-0.0.1-SNAPSHOT.jar \
  --frontend-directory frontend/dist/frontend/browser \
  --worker-package worker/worker \
  --output build/local-app
```

起動失敗時は不足しているランタイムや成果物、または失敗した部品をランチャーに表示します。部分起動を成功とは表示しません。ランチャーがループバックで一時的に空きポートを選んでバックエンドへ渡し、バックエンドがワーカー用ポートを選んで渡します。選んだポートを確保するまでの競合は失敗理由として表示し、部分起動を残しません。バックエンドだけが自分で起動して同一性を確認したワーカーを停止対象にします。停止を確認できなければ、その旨を表示して終了します。

この配布形態は同梱インストーラーではありません。Python、Java、モデルや依存物の取得・配置方法は別途決めます。
