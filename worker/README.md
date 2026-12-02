# Pythonワーカー

`worker/` はワーカーとテストの置き場。Python 3.12以降を使う。現時点の実行時依存は標準ライブラリのみで、モデルやGPUは必要としない。

```sh
cd worker
python -m unittest discover -s tests -v
```

実行IDの値と、バックエンドの代役を介した受け渡しを確認する。代役はPython内のもので、KotlinバックエンドとのHTTP接続はまだ実装・検証していない。HTTPの契約版と実際の接続は #124 で扱う。
