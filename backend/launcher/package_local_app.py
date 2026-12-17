#!/usr/bin/env python3
"""Assemble a directory bundle from already-built artifacts; does not run builds."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


def assemble(backend_jar: Path, frontend_directory: Path, worker_source: Path, output: Path) -> None:
    backend_jar = backend_jar.resolve()
    frontend_directory = frontend_directory.resolve()
    worker_source = worker_source.resolve()
    output = output.resolve()

    if not backend_jar.is_file():
        raise ValueError(f"バックエンド実行可能ファイルがありません: {backend_jar}")
    if not (frontend_directory / "index.html").is_file():
        raise ValueError(f"画面の静的ビルドに index.html がありません: {frontend_directory}")
    missing_worker_files = [
        name for name in ("__init__.py", "server.py", "execution.py", "workspace.py")
        if not (worker_source / name).is_file()
    ]
    if missing_worker_files:
        raise ValueError(f"ワーカー成果物が不足しています: {', '.join(missing_worker_files)}")
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"出力先が空ではありません: {output}")

    output.mkdir(parents=True, exist_ok=True)
    (output / "backend").mkdir(exist_ok=True)
    shutil.copy2(backend_jar, output / "backend" / "app.jar")
    shutil.copytree(frontend_directory, output / "frontend", dirs_exist_ok=True)
    worker_directory = output / "worker"
    worker_directory.mkdir(parents=True, exist_ok=True)
    shutil.copytree(worker_source, worker_directory, dirs_exist_ok=True)
    for name in ("start.py", "start.bat", "start.sh", "README.md"):
        shutil.copy2(SCRIPT_DIR / name, output / name)
    (output / "start.sh").chmod(0o755)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-jar", type=Path, required=True)
    parser.add_argument("--frontend-directory", type=Path, required=True)
    parser.add_argument("--worker-package", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        assemble(args.backend_jar, args.frontend_directory, args.worker_package, args.output)
    except (OSError, ValueError) as error:
        print(f"アプリ配布物を組み立てられません: {error}", file=sys.stderr)
        return 1
    print(f"一括ランチャーを含むアプリ配布物を作成しました: {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
