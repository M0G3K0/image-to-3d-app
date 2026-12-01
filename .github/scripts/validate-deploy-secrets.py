#!/usr/bin/env python3
import os
import sys
from deploy_secrets import normalize_secret

names = [('RENDER_API_TOKEN', 'RENDER_API_TOKEN'), ('VERCEL_TOKEN', 'VERCEL_TOKEN')]
bypass_name = os.environ.get('BYPASS_SECRET_NAME', '')
if bypass_name:
    names.append((bypass_name, 'VERCEL_BYPASS_SECRET'))
try:
    normalized = [normalize_secret(name, os.environ.get(variable, '')) for name, variable in names]
except ValueError as error:
    sys.exit(str(error))
# GitHub masks the exact configured value, so also mask the trimmed value.
if os.environ.get('GITHUB_ACTIONS') == 'true':
    for value in normalized:
        print('::add-mask::' + value.replace('%', '%25'))
print('Deployment secrets validated')
