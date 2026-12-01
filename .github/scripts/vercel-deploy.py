#!/usr/bin/env python3
import os
import sys
from deploy_secrets import normalize_secret

try:
    token = normalize_secret('VERCEL_TOKEN', os.environ.get('VERCEL_TOKEN', ''))
except ValueError as error:
    sys.exit(str(error))
os.execvp('npx', ['npx', '--yes', 'vercel@66.6.0', 'deploy', '--yes', '--token', token])
