#!/usr/bin/env bash
set -euo pipefail

# 共通文書は必須。残っている各 Example の README も検査する。
mapfile -t files < files.txt
# Example の入口も、存在するときだけ検査する。
if [[ -f ../../examples/README.md ]]; then
  files+=(../../examples/README.md)
fi
shopt -s nullglob
examples=(../../examples/*/)
for example in "${examples[@]}"; do
  if [[ ! -f "${example}README.md" ]]; then
    echo "README がない: ${example}README.md" >&2
    exit 1
  fi
  files+=("${example}README.md")
done
./node_modules/.bin/textlint --config .textlintrc.cjs "${files[@]}"
python3 -m unittest discover -s ../../.agents/skills/po-confirmation-html/scripts -p 'test_*.py' -v
