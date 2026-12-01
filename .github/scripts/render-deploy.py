#!/usr/bin/env python3
"""Deploy an immutable GHCR digest and verify Render runs that image."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
from deploy_secrets import normalize_secret

BASE = 'https://api.render.com/v1/services/'
try:
    token = normalize_secret('RENDER_API_TOKEN', os.environ.get('RENDER_API_TOKEN', ''))
except ValueError as error:
    sys.exit(str(error))
service = os.environ['RENDER_SERVICE_ID']
image = os.environ['IMAGE_REF']
credential = os.environ.get('REGISTRY_CREDENTIAL_ID', '')
credential_name = os.environ.get('REGISTRY_CREDENTIAL_NAME', '')
if not re.fullmatch(r'srv-[A-Za-z0-9-]+', service):
    sys.exit('Invalid Render service ID')
if not re.fullmatch(r'ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+@sha256:[a-f0-9]{64}', image):
    sys.exit('Invalid immutable GHCR image reference')
if credential and not re.fullmatch(r'[A-Za-z0-9_-]+', credential):
    sys.exit('Invalid Render registry credential ID')
if credential_name and not re.fullmatch(r'[A-Za-z0-9_-]+', credential_name):
    sys.exit('Invalid Render registry credential name')
if credential and credential_name:
    sys.exit('Specify either registry credential ID or name')
repository, digest = image.rsplit('@', 1)


def request(path, data=None, method=None, registry=False):
    url = ('https://api.render.com/v1/registrycredentials' if registry else BASE + service) + path
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
        method=method, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f'Render API failed: HTTP {error.code}; operation {method or "GET"} {path}')
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f'Render API request failed: {type(error).__name__}')


def configured_repository(path):
    # Render reports an image path with either a tag or a digest.
    if not isinstance(path, str):
        return ''
    return path.split('@', 1)[0].rsplit(':', 1)[0]


details = request('')
service_url = (details.get('serviceDetails') or {}).get('url', '').rstrip('/')
if not service_url or service_url != os.environ['RENDER_URL'].rstrip('/'):
    sys.exit('Render URL does not match the selected Render service URL')
if configured_repository(details.get('imagePath')) != repository:
    owner = details.get('ownerId')
    if not isinstance(owner, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', owner):
        sys.exit('Render service owner ID is missing or invalid')
    if credential_name:
        query = urllib.parse.urlencode({'ownerId': owner, 'name': credential_name})
        found = request('?' + query, registry=True)
        if not isinstance(found, list):
            sys.exit('Unexpected Render registry credentials response')
        matches = [item for item in found if item.get('name') == credential_name and item.get('registry') == 'GITHUB']
        if len(matches) != 1 or not re.fullmatch(r'rgc-[A-Za-z0-9-]+', matches[0].get('id', '')):
            sys.exit('Render GHCR credential name must match exactly one GitHub registry credential in the service workspace')
        credential = matches[0]['id']
    if not credential:
        sys.exit('Render service is not configured for this GHCR image. Register GHCR read credentials in Render and set render_registry_credential_id or render_registry_credential_name in deploy.json before retrying: ' + repository)
    request('', {'image': {'imagePath': image, 'ownerId': owner, 'registryCredentialId': credential},
                 'autoDeploy': 'no'}, method='PATCH')
    details = request('')
    if configured_repository(details.get('imagePath')) != repository:
        sys.exit('Render service did not switch to the requested GHCR image')
print('Render image repository verified:', repository, flush=True)
deploy = request('/deploys', {'imageUrl': image}, method='POST')
deploy_id = deploy.get('id', '')
if not re.fullmatch(r'dep-[A-Za-z0-9-]+', deploy_id):
    sys.exit('Render returned no valid deploy ID')
print('Render deploy ID:', deploy_id, flush=True)
for _ in range(90):
    current = request('/deploys/' + deploy_id)
    status = current.get('status')
    print('Render status:', status, flush=True)
    if status == 'live':
        actual = (current.get('image') or {}).get('sha')
        if actual != digest:
            sys.exit('Render live image digest does not match the requested digest')
        print('Render live image digest verified:', actual)
        sys.exit(0)
    if status in {'build_failed', 'pre_deploy_failed', 'update_failed', 'canceled', 'deactivated'}:
        sys.exit('Render deploy did not complete: ' + status)
    time.sleep(10)
sys.exit('Render deploy timed out after 15 minutes')
