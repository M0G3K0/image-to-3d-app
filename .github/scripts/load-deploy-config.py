#!/usr/bin/env python3
"""Read trusted deployment configuration from the workflow checkout."""
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

root = Path(os.environ['CONTROL_ROOT']).resolve()
app = os.environ['APP_PATH']
if app != '.' and not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*', app):
    sys.exit('Invalid app path: use . or a relative path without dot segments')
config_path = (root / app / 'deploy.json').resolve()
if not config_path.is_relative_to(root) or not config_path.is_file():
    sys.exit(f'deploy.json not found for {app} in the workflow checkout')
config = json.loads(config_path.read_text())
for field in ('render_service_id', 'render_url', 'vercel_org_id', 'vercel_project_id'):
    value = config.get(field)
    if not isinstance(value, str) or not value or 'REPLACE_' in value or '\n' in value or '\r' in value:
        sys.exit(f'deploy.json: configure {field} before deploying')
if not re.fullmatch(r'srv-[A-Za-z0-9-]+', config['render_service_id']):
    sys.exit('deploy.json: invalid render_service_id')
for field in ('vercel_org_id', 'vercel_project_id'):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', config[field]):
        sys.exit(f'deploy.json: invalid {field}')
u = urlsplit(config['render_url'])
if u.scheme != 'https' or not u.hostname or u.username or u.password or u.path not in ('', '/') or u.query or u.fragment:
    sys.exit('deploy.json: render_url must be an HTTPS origin')
if not isinstance(config.get('dedicated_test_db'), bool):
    sys.exit('deploy.json: dedicated_test_db must be true or false')
credential_id = config.get('render_registry_credential_id', '')
if not isinstance(credential_id, str) or (credential_id and not re.fullmatch(r'[A-Za-z0-9_-]+', credential_id)):
    sys.exit('deploy.json: invalid render_registry_credential_id')
credential_name = config.get('render_registry_credential_name', '')
if not isinstance(credential_name, str) or (credential_name and not re.fullmatch(r'[A-Za-z0-9_-]+', credential_name)):
    sys.exit('deploy.json: invalid render_registry_credential_name')
if credential_id and credential_name:
    sys.exit('deploy.json: specify registry credential ID or name, not both')
bypass_name = config.get('bypass_secret_name')
if bypass_name is not None and (not isinstance(bypass_name, str) or not re.fullmatch(r'[A-Z_][A-Z0-9_]*', bypass_name)):
    sys.exit('deploy.json: bypass_secret_name must be a GitHub Secret name')
verification = config.get('verification')
if not isinstance(verification, dict) or not re.fullmatch(r'/api/[A-Za-z0-9_-]+', verification.get('api_path', '')):
    sys.exit('deploy.json: invalid verification.api_path')
if not isinstance(verification.get('heading'), str) or not verification['heading'].strip() or '\n' in verification['heading'] or '\r' in verification['heading']:
    sys.exit('deploy.json: invalid verification.heading')
# A dedicated DB is a deliberate opt-in and must contain the complete check.
if config['dedicated_test_db']:
    create, steps, cleanup = (verification.get(key) for key in ('create', 'steps', 'cleanup'))
    if not isinstance(create, dict) or not isinstance(steps, list) or not steps or not isinstance(cleanup, dict):
        sys.exit('deploy.json: dedicated DB requires create, steps and cleanup')
    if create.get('method') != 'POST' or cleanup.get('method') not in ('POST', 'DELETE'):
        sys.exit('deploy.json: create and cleanup methods are invalid')
    for step in [create, *steps, cleanup]:
        if not isinstance(step, dict) or step.get('method') not in ('GET', 'POST', 'DELETE'):
            sys.exit('deploy.json: invalid verification step')
        if not re.fullmatch(r'/api/[A-Za-z0-9_/$-]+', step.get('path', '')):
            sys.exit('deploy.json: invalid verification step path')
        for key in ('verify_absent', 'verify_contains'):
            if key in step and not re.fullmatch(r'/api/[A-Za-z0-9_/$-]+', step[key]):
                sys.exit('deploy.json: invalid verification check path')
with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
    for key in ('render_service_id', 'render_url', 'vercel_org_id', 'vercel_project_id'):
        print(f'{key}={config[key]}', file=out)
    print(f'render_registry_credential_id={credential_id}', file=out)
    print(f'render_registry_credential_name={credential_name}', file=out)
    print(f'dedicated_test_db={str(config["dedicated_test_db"]).lower()}', file=out)
    print(f'bypass_secret_name={bypass_name or ""}', file=out)
    print(f'config_path={config_path}', file=out)
print(f'Configuration validated for {app}')
