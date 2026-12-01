#!/usr/bin/env python3
"""Verify read-only availability and run configured checks on a dedicated DB."""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
import uuid
from pathlib import Path
from deploy_secrets import normalize_secret

config = json.loads(Path(os.environ['DEPLOY_CONFIG']).read_text())
verification = config['verification']
render = os.environ['RENDER_URL'].rstrip('/')
frontend = os.environ['FRONTEND_URL'].rstrip('/')
api_path = verification['api_path']
bypass = ''
if config.get('bypass_secret_name'):
    try:
        bypass = normalize_secret(config['bypass_secret_name'], os.environ.get('VERCEL_BYPASS_SECRET', ''))
    except ValueError as error:
        sys.exit(str(error))


def origin(url):
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme.lower(), parsed.netloc.lower()


class SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if origin(newurl) != origin(frontend):
            raise urllib.error.HTTPError(newurl, code, 'Cross-origin redirect blocked', headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def call(url, method='GET', payload=None):
    headers = {'Content-Type': 'application/json', 'Cache-Control': 'no-cache'}
    protected_frontend = bool(bypass) and origin(url) == origin(frontend)
    if protected_frontend:
        headers['x-vercel-protection-bypass'] = bypass
    request = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,
        method=method, headers=headers)
    opener = urllib.request.build_opener(SameOriginRedirect()) if protected_frontend else None
    with (opener.open(request, timeout=20) if opener else urllib.request.urlopen(request, timeout=20)) as response:
        return response.status, response.read()


for attempt in range(12):
    try:
        _, data = call(render + api_path)
        if not isinstance(json.loads(data), list):
            raise ValueError('API did not return a list')
        break
    except (OSError, ValueError) as error:
        print(f'API readiness attempt {attempt + 1}/12: {type(error).__name__}', flush=True)
        if attempt == 11:
            raise
        time.sleep(10)
print('Render API: OK', flush=True)
status, html = call(frontend + '/')
if status != 200 or b'<app-root' not in html:
    sys.exit('Frontend HTML did not contain the Angular root')
_, data = call(frontend + api_path)
if not isinstance(json.loads(data), list):
    sys.exit('Frontend API proxy did not return a list')
print('Frontend HTML and API proxy: OK', flush=True)
if config['dedicated_test_db'] is not True:
    print('Write test: SKIPPED (dedicated_test_db is not true)')
    sys.exit(0)

values = {'name': 'deploy-smoke-' + str(uuid.uuid4()), 'borrower': 'deploy-smoke'}


def substitute(value, path=False):
    if isinstance(value, dict):
        return {key: substitute(item) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    for key, item in values.items():
        replacement = urllib.parse.quote(str(item), safe='') if path else str(item)
        value = value.replace('$' + key, replacement)
    if '$' in value:
        raise ValueError('Missing value for configured verification step')
    return value


def execute(step):
    path = substitute(step['path'], path=True)
    if not path.startswith('/api/') or path.startswith('//') or '?' in path or '#' in path:
        raise ValueError('Verification path must be under /api/')
    method = step['method']
    if method not in {'GET', 'POST', 'DELETE'}:
        raise ValueError('Unsupported verification method')
    _, raw = call(frontend + path, method, substitute(step.get('body')))
    result = json.loads(raw) if raw else None
    for key, field in step.get('capture', {}).items():
        value = result.get(field) if isinstance(result, dict) else None
        if not isinstance(value, str) or not value:
            raise RuntimeError('Response did not contain ' + field)
        values[key] = value
    if 'equals' in step:
        expected = substitute(step['equals'])
        if not isinstance(result, dict) or any(key not in result or result[key] != value for key, value in expected.items()):
            raise RuntimeError('Response did not match expected fields')
    if 'contains' in step:
        expected = substitute(step['contains'])
        if not isinstance(result, list) or not any(all(item.get(key) == value for key, value in expected.items()) for item in result):
            raise RuntimeError('Expected item was not found in list')
    if 'verify_absent' in step:
        _, listed = call(frontend + substitute(step['verify_absent'], path=True))
        if any(item.get('id') == values['id'] for item in json.loads(listed)):
            raise RuntimeError('Test item still exists after deletion')
    if 'verify_contains' in step:
        _, listed = call(frontend + substitute(step['verify_contains'], path=True))
        expected = substitute(step['contains_after'])
        if not any(all(item.get(key) == value for key, value in expected.items()) for item in json.loads(listed)):
            raise RuntimeError('Expected item was not found after cleanup')


created = False
try:
    execute(verification['create'])
    created = True
    print('Created test data:', values['name'], values.get('id', ''), flush=True)
    for step in verification['steps']:
        execute(step)
    print('Write test: configured steps OK', flush=True)
finally:
    if created:
        try:
            execute(verification['cleanup'])
            print('Write test: configured cleanup OK', flush=True)
        finally:
            if verification.get('residual_notice'):
                print(verification['residual_notice'], flush=True)
    else:
        print('Write test: creation outcome may be unknown; check for', values['name'], file=sys.stderr)
