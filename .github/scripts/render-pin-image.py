#!/usr/bin/env python3
"""Pin the verified image as the Render service's configured reference."""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from deploy_secrets import normalize_secret

try:
    token = normalize_secret('RENDER_API_TOKEN', os.environ.get('RENDER_API_TOKEN', ''))
except ValueError as error:
    sys.exit(str(error))
service = os.environ['RENDER_SERVICE_ID']
image = os.environ['IMAGE_REF']
if not re.fullmatch(r'srv-[A-Za-z0-9-]+', service):
    sys.exit('Invalid Render service ID')
if not re.fullmatch(r'ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+@sha256:[a-f0-9]{64}', image):
    sys.exit('Invalid immutable GHCR image reference')
url = 'https://api.render.com/v1/services/' + service


def request(data=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None,
        method='PATCH' if data is not None else 'GET',
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f'Render image reference update failed: HTTP {error.code}')
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f'Render image reference update failed: {type(error).__name__}')


details = request()
if (details.get('serviceDetails') or {}).get('url', '').rstrip('/') != os.environ['RENDER_URL'].rstrip('/'):
    sys.exit('Render URL does not match the selected service')
if details.get('imagePath') != image:
    owner = details.get('ownerId')
    if not isinstance(owner, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', owner):
        sys.exit('Render service owner ID is missing or invalid')
    registry = details.get('registryCredential')
    body = {'imagePath': image, 'ownerId': owner}
    if registry is not None:
        credential = registry.get('id') if isinstance(registry, dict) else None
        if not isinstance(credential, str) or not re.fullmatch(r'rgc-[A-Za-z0-9-]+', credential):
            sys.exit('Render registry credential ID is missing or invalid')
        body['registryCredentialId'] = credential
    request({'image': body})
    details = request()
if details.get('imagePath') != image:
    sys.exit('Render configured image does not match the verified digest; cleanup refused')
print('Render configured image verified:', image)
