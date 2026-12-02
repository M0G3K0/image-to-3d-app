#!/usr/bin/env python3
"""Discover existing apps and select checks from changed paths."""
import json
import os
import subprocess
from pathlib import Path


def discover(root):
    root = Path(root)
    apps = [Path('.')]
    examples = root / 'examples'
    if examples.exists():
        apps += [Path('examples') / app.name for app in sorted(examples.iterdir())
                 if app.is_dir() and not app.name.startswith('.')]
    for app in apps:
        for required in ('frontend/package.json', 'frontend/package-lock.json', 'backend/gradlew'):
            if not (root / app / required).is_file():
                raise ValueError(f'Missing {app / required}')
    for app in apps[1:]:
        if not (root / app / "README.md").is_file():
            raise ValueError(f"Missing {app / 'README.md'}")
    return ([str(app / 'frontend') for app in apps],
            [str(app / 'backend') for app in apps])


def select(root, changed, full=False):
    frontend, backend = discover(root)
    apps = {str(Path(p).parent): (p, backend[i]) for i, p in enumerate(frontend)}
    selected = set()
    documentation = deployment = worker = full
    worker_boundary = False
    for path in changed:
        if (path.startswith(('.github/workflows/', '.github/scripts/'))
                or path in ('compose.yaml', '.github/dependabot.yml', '.gitignore')):
            full = True
        elif path.startswith('worker/'):
            worker = True
            worker_boundary = True
            if path.lower().endswith('.md'):
                documentation = True
        elif path.startswith('docs/') or path.startswith('.agents/') or path.lower().endswith('.md'):
            documentation = True
        elif path.endswith('/deploy.json') or path == 'deploy.json':
            deployment = True
        elif path.startswith(('frontend/', 'backend/')):
            selected.add('.')
            if path.startswith('backend/'):
                worker = True
        elif path.startswith('examples/'):
            parts = Path(path).parts
            if len(parts) >= 3:
                selected.add(str(Path(*parts[:2])))
            else:
                full = True
        else:
            # Unknown shared configuration is checked conservatively.
            full = True
        if path.endswith('/vercel.json'):
            deployment = True
    if full:
        return {'frontend': frontend, 'backend': backend, 'documentation': True, 'deployment': True, 'worker': True}
    chosen = [apps[a] for a in apps if a in selected]
    selected_backend = [a[1] for a in chosen]
    if worker_boundary and 'backend' not in selected_backend:
        selected_backend.append('backend')
    return {'frontend': [a[0] for a in chosen], 'backend': selected_backend,
            'documentation': documentation, 'deployment': deployment, 'worker': worker}


def changed_paths(base, head):
    # Both names of a rename must be checked, even when it crosses app boundaries.
    result = subprocess.run(['git', 'diff', '--no-renames', '--name-only', '-z', f'{base}...{head}'],
                            check=True, stdout=subprocess.PIPE)
    return [os.fsdecode(path) for path in result.stdout.split(b'\0') if path]


def main():
    event = os.environ['GITHUB_EVENT_NAME']
    # Every push to main validates the whole repository, including merges.
    files = [] if event == 'push' else changed_paths(os.environ['BASE_SHA'], os.environ['HEAD_SHA'])
    result = select(Path.cwd(), files, full=event == 'push')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        for name, value in result.items():
            encoded = json.dumps(value, separators=(',', ':'))
            print(f'{name}={encoded}', file=output)
            print(f'{name}: {encoded}')


if __name__ == '__main__':
    main()
