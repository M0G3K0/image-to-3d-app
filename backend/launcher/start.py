#!/usr/bin/env python3
"""Start a prebuilt local application bundle; this script never builds source code."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import unquote, urlsplit

STARTUP_TIMEOUT_SECONDS = 45
STOP_TIMEOUT_SECONDS = 12
READY_PREFIX = "APP_READY "
SHUTDOWN_PREFIX = "APP_SHUTDOWN_RESULT "


class _FrontendAssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.local_assets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "base":
            return
        for name, value in attrs:
            if name not in {"src", "href"} or not value:
                continue
            parsed = urlsplit(value)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            self.local_assets.append(unquote(parsed.path.lstrip("/")))


def bundle_problems(root: Path) -> list[str]:
    required = [
        (root / "backend" / "app.jar", "backend/app.jar"),
        (root / "frontend" / "index.html", "frontend/index.html"),
        (root / "worker" / "__init__.py", "worker/__init__.py"),
        (root / "worker" / "server.py", "worker/server.py"),
        (root / "worker" / "execution.py", "worker/execution.py"),
        (root / "worker" / "workspace.py", "worker/workspace.py"),
    ]
    problems = [f"成果物 {relative} がありません" for path, relative in required if not path.is_file()]
    index = root / "frontend" / "index.html"
    if index.is_file():
        parser = _FrontendAssetParser()
        try:
            parser.feed(index.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as error:
            problems.append(f"画面の index.html を読めません: {error}")
        else:
            frontend_root = (root / "frontend").resolve()
            for relative in parser.local_assets:
                asset = (frontend_root / relative).resolve()
                if not asset.is_relative_to(frontend_root) or not asset.is_file():
                    problems.append(f"画面の静的ファイル frontend/{relative} がありません")
    return problems


def java_major_version(java: str, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> int | None:
    try:
        result = run([java, "-version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = f"{result.stdout}\n{result.stderr}"
    match = re.search(r'\bversion\s+"?(\d+)(?:\.(\d+))?', output)
    if not match:
        match = re.search(r'\bopenjdk\s+(\d+)(?:\.(\d+))?', output)
    if not match:
        return None
    major = int(match.group(1))
    return int(match.group(2)) if major == 1 and match.group(2) else major


def runtime_problems(
    java_path: str | None,
    java_version: int | None,
    python_version: tuple[int, int] = sys.version_info[:2],
) -> list[str]:
    problems: list[str] = []
    if java_path is None:
        problems.append("Java 21 以上が PATH にありません")
    elif java_version is None:
        problems.append("Java のバージョンを確認できません")
    elif java_version < 21:
        problems.append(f"Java 21 以上が必要ですが、Java {java_version} が見つかりました")
    if python_version < (3, 12):
        problems.append(f"Python 3.12 以上が必要ですが、Python {python_version[0]}.{python_version[1]} です")
    return problems


def select_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def backend_command(root: Path, java_path: str, python_path: str, backend_port: int, worker_port: int) -> list[str]:
    return [
        java_path,
        "-jar",
        str(root / "backend" / "app.jar"),
        "--spring.profiles.active=desktop",
        "--server.address=127.0.0.1",
        f"--server.port={backend_port}",
        f"--app.home={root}",
        f"--app.frontend-directory={root / 'frontend'}",
        f"--app.worker-python={python_path}",
        f"--app.worker-port={worker_port}",
    ]


def parse_ready(line: str) -> dict[str, str] | None:
    if not line.startswith(READY_PREFIX):
        return None
    try:
        value = json.loads(line[len(READY_PREFIX) :])
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or value.get("state") != "RUNNING":
        return None
    if not all(isinstance(value.get(key), str) for key in ("backendAddress", "workerAddress")):
        return None
    for key in ("backendAddress", "workerAddress"):
        try:
            address = urlsplit(value[key])
            port = address.port
        except ValueError:
            return None
        if (
            address.scheme != "http"
            or address.hostname != "127.0.0.1"
            or port is None
            or not 1 <= port <= 65535
            or address.path not in ("", "/")
            or address.username is not None
            or address.password is not None
        ):
            return None
    return value


def parse_shutdown_result(line: str) -> str | None:
    if not line.startswith(SHUTDOWN_PREFIX):
        return None
    result = line[len(SHUTDOWN_PREFIX) :].strip()
    return result if result in {"STOPPED", "CONFIRMATION_UNKNOWN"} else "CONFIRMATION_UNKNOWN"


def _read_lines(stream: Iterable[str], output: queue.Queue[str | None]) -> None:
    try:
        for line in stream:
            output.put(line)
    finally:
        output.put(None)


def _request_shutdown(address: str) -> str:
    request = urllib.request.Request(
        f"{address}/api/app/shutdown",
        data=b"{}",
        headers={"Content-Type": "application/json", "Origin": address},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=STOP_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return payload.get("state", "CONFIRMATION_UNKNOWN")
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return "CONFIRMATION_UNKNOWN"


def supervise(root: Path, command: list[str], open_browser: Callable[[str], bool] = webbrowser.open) -> int:
    process = subprocess.Popen(
        command,
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert process.stdout is not None
    output: queue.Queue[str | None] = queue.Queue()
    reader = threading.Thread(target=_read_lines, args=(process.stdout, output), daemon=True)
    reader.start()

    ready: dict[str, str] | None = None
    startup_deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    try:
        while True:
            timeout = None if ready else max(0, startup_deadline - time.monotonic())
            if timeout == 0:
                print("起動が制限時間内に完了しませんでした。所有するバックエンドへ終了を要求します。", file=sys.stderr)
                process.terminate()
                try:
                    process.wait(timeout=STOP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    print("停止確認不能です。起動途中の子プロセスを推測で終了していません。", file=sys.stderr)
                return 1

            try:
                line = output.get(timeout=timeout)
            except queue.Empty:
                continue
            if line is None:
                return_code = process.wait()
                if not ready:
                    print(f"アプリの起動に失敗しました（終了コード {return_code}）。上に表示された部品名と理由を確認してください。", file=sys.stderr)
                    return 1
                return return_code

            print(line, end="", flush=True)
            parsed = parse_ready(line.strip())
            if parsed and not ready:
                ready = parsed
                print(f"画面・バックエンド: {ready['backendAddress']}", flush=True)
                print(f"ワーカー: {ready['workerAddress']}", flush=True)
                if not open_browser(ready["backendAddress"]):
                    print(f"ブラウザーを開けませんでした。次の接続先を開いてください: {ready['backendAddress']}", file=sys.stderr)
                continue

            shutdown_result = parse_shutdown_result(line.strip())
            if ready and shutdown_result:
                try:
                    return_code = process.wait(timeout=STOP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    print("確認不能です。バックエンドの終了を確認できないままランチャーを終了します。", file=sys.stderr)
                    return 1
                if shutdown_result == "STOPPED":
                    print("ワーカーとバックエンドの停止を確認しました。", flush=True)
                    return return_code
                print("停止確認不能です。ワーカーの停止を確認できませんでした。", file=sys.stderr)
                return 1
    except KeyboardInterrupt:
        shutdown_result = "CONFIRMATION_UNKNOWN"
        if ready:
            shutdown_result = _request_shutdown(ready["backendAddress"])
        try:
            process.wait(timeout=STOP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            print("確認不能です。停止未確認のプロセスを追加操作せず、ランチャーを終了します。", file=sys.stderr)
            return 1
        if shutdown_result == "STOPPED":
            print("ワーカーとバックエンドの停止を確認しました。", flush=True)
            return 0
        print("停止確認不能です。ワーカーまたはバックエンドの停止を確認できませんでした。", file=sys.stderr)
        return 1


def main() -> int:
    root = Path(__file__).resolve().parent
    errors = bundle_problems(root)
    java_path = shutil.which("java")
    java_version = java_major_version(java_path) if java_path else None
    errors.extend(runtime_problems(java_path, java_version))
    if errors:
        print("アプリを起動できません:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    python_path = str(Path(sys.executable).resolve())
    backend_port = select_loopback_port()
    worker_port = select_loopback_port()
    while worker_port == backend_port:
        worker_port = select_loopback_port()
    return supervise(root, backend_command(root, java_path, python_path, backend_port, worker_port))


if __name__ == "__main__":
    raise SystemExit(main())
