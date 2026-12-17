# Pythonワーカー

`worker/` はワーカーとテストの置き場。Python 3.12以降を使う。

マスク候補推定は、公式の `segment-anything==1.0` と SAM 1 ViT-B の初期実装を使う。実行依存は `pip install -e '.[sam1]'` で導入できる。チェックポイント `sam_vit_b_01ec64.pth` はリポジトリに含めず、`APP_SAM_VIT_B_CHECKPOINT` でそのパスを指定する。チェックポイントと依存物の利用者向け取得・初回準備は [#167](https://github.com/M0G3K0/image-to-3d-app/issues/167) で扱う。このワーカーは実行時にダウンロードしない。依存・チェックポイントを利用できない場合は、推定実行が `FAILED` になり、候補出力を返さない。

テストは `pip install -e '.[test]'` の後に実行する。SAMモデル・重み・GPUはCIに持ち込まず、モデル境界を代役で検証する。

```sh
cd worker
python -m unittest discover -s tests -v
```

実行IDとハンドシェイクをワーカー単体で確認する。バックエンド側のテストでは、実際のPythonプロセスとのHTTP接続と、代役による版・同一性の不一致を確認する。利用者向けの起動への接続は #128 で扱う。
