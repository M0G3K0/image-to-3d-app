#!/bin/sh
set -u
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR"

PYTHON=
for CANDIDATE in python3.12 python3 python; do
  CANDIDATE_PATH=$(command -v "$CANDIDATE" || true)
  if [ -n "$CANDIDATE_PATH" ] && "$CANDIDATE_PATH" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
    PYTHON=$CANDIDATE_PATH
    break
  fi
done
if [ -z "$PYTHON" ]; then
  echo "アプリを起動できません: Python 3.12 以上が PATH にありません。" >&2
  exit 1
fi

"$PYTHON" "$SCRIPT_DIR/start.py"
STATUS=$?
if [ "$STATUS" -ne 0 ] && [ -t 0 ]; then
  printf "Enter キーで閉じます。"
  read -r _
fi
exit "$STATUS"
