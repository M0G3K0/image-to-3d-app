#!/usr/bin/env python3
"""スキルの限定的な形式検証。意味や発動の品質は判定しない。"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


def validate(directory: Path) -> list[str]:
    errors: list[str] = []
    path = directory / 'SKILL.md'
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError) as exc:
        return [f'SKILL.md を読めません: {exc}']
    match = re.match(r'\A---\s*\n(.*?)\n---\s*\n', text, re.DOTALL)
    if not match:
        return ['先頭の frontmatter を確認できません']
    meta = match.group(1)
    for field in ('name', 'description'):
        values = re.findall(rf'(?m)^{field}:[ \t]*(.*)$', meta)
        if len(values) != 1:
            errors.append(f'{field} は空でない単一行を1つ指定してください')
            continue
        value = values[0].strip()
        if len(value) >= 2 and value[0] in ('"', "'") and value[-1] == value[0]:
            value = value[1:-1].strip()
        if not value:
            errors.append(f'{field} は空でない値を指定してください')
        elif field == 'name':
            if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', value):
                errors.append('name は小文字英数字とハイフンで指定してください')
            if value != directory.name:
                errors.append('name とディレクトリ名が一致しません')
    body = text[match.end():]
    for target in re.findall(r'(?<!!)\[[^\]]+\]\(([^\s)]+)(?:\s+[^)]*)?\)', body):
        url = urlsplit(target)
        if url.scheme or url.netloc or not url.path:
            continue
        candidate = directory / unquote(url.path)
        if not candidate.exists():
            errors.append(f'参照先がありません: {target}')
    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print('使い方: python3 validate_skill.py <スキルのディレクトリ>', file=sys.stderr)
        return 2
    errors = validate(Path(sys.argv[1]))
    if errors:
        for error in errors:
            print(f'NG: {error}', file=sys.stderr)
        return 1
    print('OK: 限定的な形式検証に成功しました。内容・発動の品質は未検証です。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
