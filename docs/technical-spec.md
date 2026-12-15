# 共通契約

この文書は、複数の主題をまたぐ用語と契約を示す。仕様移行の試行中であり、全主題の移行は完了していない。未移行の判断は各Issueを参照する。

## 用語

- **ジョブ**: 画像、確定マスク、注記から生成までを扱う単位。
- **実行**: 生成や整形など、処理を試みる単位。
- **結果**: 成功して確定し、後続の操作に利用できる出力。

## 横断する契約

- 実行に使う入力は開始時点で固定し、編集中の状態と区別する。
- 成功して確定した結果の内容は変更しない。以後の操作は入力の版から新しい版を作る。
- 保存に失敗した結果を成功として扱わず、既存の結果や元データを壊さない。
- 重いワーカー処理は同時に1件とする。キャンセル要求と停止確認を区別する。

## 主題別仕様の一覧

各主題の詳細契約は、対応する仕様書を参照する。Issue番号や判断の経緯は仕様書内の出典リンクからたどる。

| 仕様書 | 主題 |
| --- | --- |
| [第一版の範囲と動作環境](specs/first-edition-scope.md) | 第一版のMust範囲とWindows・ローカル動作環境の扱い |
| [画像入力・前処理](specs/image-input-preprocessing.md) | 画像の読み込み、マスク、生成用画像の準備 |
| [ジョブと処理の実行](specs/job-execution.md) | ジョブ、処理の実行、結果の振る舞い |
| [保存・履歴・復旧](specs/storage-history-recovery.md) | データの保存、履歴、削除、復旧 |
| [生成と整形・整列](specs/generation-mesh.md) | 生成、メッシュ整列・整形、品質不足時の改善 |
| [品質とWindows実機確認](specs/quality-validation.md) | 品質判断とWindows実機確認の追跡 |
| [3D表示と画面操作](specs/display-controls.md) | 画面構成、3D表示、利用者の操作 |
| [ワーカー境界と起動](specs/worker-startup.md) | 起動・終了、バックエンドとワーカーの境界 |

出典: [#30](https://github.com/M0G3K0/image-to-3d-app/issues/30)、[#31](https://github.com/M0G3K0/image-to-3d-app/issues/31)、[#32](https://github.com/M0G3K0/image-to-3d-app/issues/32)、[#36](https://github.com/M0G3K0/image-to-3d-app/issues/36)
