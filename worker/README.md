# Pythonワーカー

`worker/` はワーカーとテストの置き場。Python 3.12以降を使う。現時点の実行時依存は標準ライブラリのみで、モデルやGPUは必要としない。

```sh
cd worker
python -m unittest discover -s tests -v
```

実行IDとハンドシェイクをワーカー単体で確認する。バックエンド側のテストでは、実際のPythonプロセスとのHTTP接続と、代役による版・同一性の不一致を確認する。利用者向けの起動への接続は #128 で扱う。
