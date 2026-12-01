#!/usr/bin/env python3
"""Keep the successfully deployed GHCR digest and remove older versions."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from deploy_secrets import normalize_secret

try:
    token = normalize_secret('GH_TOKEN', os.environ.get('GH_TOKEN', ''))
except ValueError as error:
    sys.exit(str(error))
repo = os.environ['GITHUB_REPOSITORY'].lower()
image = os.environ['IMAGE_REPOSITORY'].lower()
digest = os.environ['IMAGE_DIGEST']
service = os.environ['RENDER_SERVICE_ID'].lower()
if not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+', repo):
    sys.exit('Invalid GitHub repository')
owner, repo_name = repo.split('/')
if not re.fullmatch(r'srv-[a-z0-9-]+', service):
    sys.exit('Invalid Render service ID')
expected = f'ghcr.io/{owner}/{repo_name}-{service}'
if image != expected:
    sys.exit('Image does not match the repository and service')
if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
    sys.exit('Invalid image digest')
package = image.rsplit('/', 1)[1]
api = os.environ.get('GITHUB_API_URL', 'https://api.github.com').rstrip('/')


def request(path, method='GET'):
    req = urllib.request.Request(api + path, method=method, headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        sys.exit(f'GHCR cleanup failed: HTTP {error.code}; {method} {path}')
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f'GHCR cleanup failed: {type(error).__name__}')


account = request('/users/' + urllib.parse.quote(owner, safe=''))
kind = account.get('type')
if kind not in ('User', 'Organization'):
    sys.exit('Unsupported package owner type')
base = ('/orgs/' if kind == 'Organization' else '/users/') + owner + '/packages/container/' + package
info = request(base)
package_owner = (info.get('owner') or {}).get('login', '').lower()
if package_owner != owner or info.get('name', '').lower() != package:
    sys.exit('GHCR package owner or name does not match; refusing to delete versions')
linked = (info.get('repository') or {}).get('full_name', '').lower()
if linked and linked != repo:
    sys.exit('GHCR package is linked to another repository; refusing to delete versions')
versions = []
page = 1
while True:
    batch = request(f'{base}/versions?per_page=100&page={page}')
    if not isinstance(batch, list):
        sys.exit('Unexpected GHCR versions response')
    versions.extend(batch)
    if len(batch) < 100:
        break
    page += 1
current = [version for version in versions if version.get('name') == digest]
if len(current) != 1:
    sys.exit('Successfully deployed digest was not found uniquely; refusing cleanup')
for version in versions:
    if version.get('name') == digest:
        continue
    version_id = version.get('id')
    if not isinstance(version_id, int) or version_id <= 0:
        sys.exit('Invalid GHCR version ID; refusing cleanup')
    request(f'{base}/versions/{version_id}', method='DELETE')
    print('Deleted old GHCR version:', version_id, flush=True)
print(f'Kept deployed digest {digest}; removed {len(versions) - 1} old version(s).')
