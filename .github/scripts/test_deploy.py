import io
import json
import os
import runpy
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import urllib.error
import subprocess
from deploy_secrets import normalize_secret

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent


def fixture(target):
    name = 'item.json' if target == 'item-management' else 'equipment.json'
    return json.loads((ROOT / 'fixtures' / name).read_text())


class SecretTest(unittest.TestCase):
    def test_whitespace_is_trimmed_and_header_controls_are_rejected(self):
        self.assertEqual(normalize_secret('TOKEN', ' \r\nabc\t '), 'abc')
        for bad in ('', ' \r\n', 'abc\ndef', 'abc\rdef', 'abc\tdef', 'abc def', 'abc\x7fdef', 'abc漢def'):
            with self.subTest(value=repr(bad)), self.assertRaises(ValueError) as result:
                normalize_secret('TOKEN', bad)
            self.assertIn('TOKEN', str(result.exception))
            if bad.strip(): self.assertNotIn(bad, str(result.exception))

    def test_vercel_cli_receives_trimmed_token(self):
        with patch.dict(os.environ, {'VERCEL_TOKEN': ' \ntest-token\r\n '}), patch('os.execvp') as execute:
            runpy.run_path(str(ROOT / 'vercel-deploy.py'), run_name='__main__')
        self.assertEqual(execute.call_args.args[1][-1], 'test-token')

    def test_invalid_vercel_token_does_not_execute_cli(self):
        with patch.dict(os.environ, {'VERCEL_TOKEN': 'bad\ntoken'}), patch('os.execvp') as execute:
            with self.assertRaisesRegex(SystemExit, 'VERCEL_TOKEN contains') as result:
                runpy.run_path(str(ROOT / 'vercel-deploy.py'), run_name='__main__')
        self.assertNotIn('bad', str(result.exception))
        execute.assert_not_called()

    def test_validate_checks_dynamic_bypass_secret_by_name(self):
        variables = {'RENDER_API_TOKEN': ' valid ', 'VERCEL_TOKEN': ' valid ',
                     'BYPASS_SECRET_NAME': 'MY_BYPASS', 'VERCEL_BYPASS_SECRET': 'bad\nsecret',
                     'GITHUB_ACTIONS': 'false'}
        with patch.dict(os.environ, variables), self.assertRaisesRegex(SystemExit, 'MY_BYPASS contains') as result:
            runpy.run_path(str(ROOT / 'validate-deploy-secrets.py'), run_name='__main__')
        self.assertNotIn('bad', str(result.exception))


class Response:
    def __init__(self, value, status=200):
        self.value, self.status = value, status

    def __enter__(self): return self
    def __exit__(self, *_): pass
    def read(self): return json.dumps(self.value).encode()


class RenderDeployTest(unittest.TestCase):
    digest = 'sha256:' + 'a' * 64
    repository = 'ghcr.io/owner/repo-srv-test'

    def run_deploy(self, live_digest=None, image_path=None, credential='', credential_name='', found=None, api_error=None):
        requests = []
        state = {'image': image_path or self.repository + ':old'}
        def fake_open(request, timeout):
            requests.append(request)
            if api_error:
                raise api_error
            if '/registrycredentials?' in request.full_url:
                return Response(found if found is not None else [{'id': 'rgc-123', 'name': credential_name, 'registry': 'GITHUB'}])
            if request.full_url.endswith('/services/srv-test'):
                if request.get_method() == 'PATCH':
                    state['image'] = json.loads(request.data)['image']['imagePath']
                    return Response({})
                return Response({'ownerId': 'tea-owner', 'imagePath': state['image'],
                                 'serviceDetails': {'url': 'https://item.onrender.com'}})
            if request.get_method() == 'POST':
                return Response({'id': 'dep-test'})
            return Response({'status': 'live', 'image': {'sha': live_digest or self.digest}})
        variables = {'RENDER_API_TOKEN': ' \ntoken\r\n ', 'RENDER_SERVICE_ID': 'srv-test',
                     'IMAGE_REF': self.repository + '@' + self.digest,
                     'REGISTRY_CREDENTIAL_ID': credential, 'REGISTRY_CREDENTIAL_NAME': credential_name,
                     'RENDER_URL': 'https://item.onrender.com'}
        with patch.dict(os.environ, variables), patch('urllib.request.urlopen', side_effect=fake_open), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(ROOT / 'render-deploy.py'), run_name='__main__')
        return result.exception.code, requests

    def test_invalid_render_token_fails_without_sending(self):
        variables = {'RENDER_API_TOKEN': 'bad\ntoken', 'RENDER_SERVICE_ID': 'srv-test',
                     'IMAGE_REF': self.repository + '@' + self.digest, 'RENDER_URL': 'https://item.onrender.com'}
        with patch.dict(os.environ, variables), patch('urllib.request.urlopen') as request:
            with self.assertRaisesRegex(SystemExit, 'RENDER_API_TOKEN contains') as result:
                runpy.run_path(str(ROOT / 'render-deploy.py'), run_name='__main__')
        self.assertNotIn('bad', str(result.exception))
        request.assert_not_called()

    def test_deploys_digest_without_a_git_commit(self):
        result, requests = self.run_deploy()
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(requests[1].data), {'imageUrl': self.repository + '@' + self.digest})
        self.assertEqual(requests[1].get_header('Authorization'), 'Bearer token')

    def test_live_different_digest_fails(self):
        result, _ = self.run_deploy(live_digest='sha256:' + 'b' * 64)
        self.assertIn('does not match', result)

    def test_wrong_repository_without_credential_fails_before_deploy(self):
        result, requests = self.run_deploy(image_path='ghcr.io/owner/other:latest')
        self.assertIn('render_registry_credential_id', result)
        self.assertEqual(len(requests), 1)

    def test_wrong_repository_is_patched_only_with_credential(self):
        result, requests = self.run_deploy(image_path='ghcr.io/owner/other:latest', credential='rcr-123')
        self.assertEqual(result, 0)
        self.assertEqual(requests[1].get_method(), 'PATCH')
        self.assertEqual(json.loads(requests[1].data)['image']['registryCredentialId'], 'rcr-123')
        self.assertEqual(json.loads(requests[3].data), {'imageUrl': self.repository + '@' + self.digest})


    def test_unique_github_credential_name_is_resolved_in_service_workspace(self):
        result, requests = self.run_deploy(image_path='ghcr.io/owner/other:old', credential_name='ghcr-test')
        self.assertEqual(result, 0)
        self.assertIn('ownerId=tea-owner', requests[1].full_url)
        self.assertIn('name=ghcr-test', requests[1].full_url)
        self.assertEqual(json.loads(requests[2].data)['image']['registryCredentialId'], 'rgc-123')

    def test_duplicate_or_wrong_registry_credentials_are_rejected(self):
        values = [
            [{'id': 'rgc-1', 'name': 'ghcr-test', 'registry': 'DOCKER'}],
            [{'id': 'rgc-1', 'name': 'ghcr-test', 'registry': 'GITHUB'},
             {'id': 'rgc-2', 'name': 'ghcr-test', 'registry': 'GITHUB'}],
        ]
        for found in values:
            with self.subTest(found=found):
                result, requests = self.run_deploy(image_path='ghcr.io/owner/other:old', credential_name='ghcr-test', found=found)
                self.assertIn('exactly one', result)
                self.assertFalse(any(request.get_method() in ('POST', 'PATCH') for request in requests))


class RenderPinImageTest(unittest.TestCase):
    image = 'ghcr.io/owner/repo-srv-test@sha256:' + 'a' * 64

    def execute(self, current, apply_patch=True, url='https://item.onrender.com'):
        requests = []
        state = {'image': current}
        def fake_open(request, timeout):
            requests.append(request)
            if request.get_method() == 'PATCH':
                if apply_patch:
                    state['image'] = json.loads(request.data)['image']['imagePath']
                return Response({})
            return Response({'imagePath': state['image'], 'ownerId': 'tea-owner',
                             'registryCredential': {'id': 'rgc-123'},
                             'serviceDetails': {'url': url}})
        variables = {'RENDER_API_TOKEN': 'token', 'RENDER_SERVICE_ID': 'srv-test',
                     'IMAGE_REF': self.image, 'RENDER_URL': 'https://item.onrender.com'}
        with patch.dict(os.environ, variables), patch('urllib.request.urlopen', side_effect=fake_open), redirect_stdout(io.StringIO()):
            try:
                runpy.run_path(str(ROOT / 'render-pin-image.py'), run_name='__main__')
            except SystemExit as exc:
                return exc.code, requests
        return 0, requests

    def test_old_digest_is_updated_and_verified_without_losing_credential(self):
        result, requests = self.execute('ghcr.io/owner/repo-srv-test@sha256:' + 'b' * 64)
        self.assertEqual(result, 0)
        self.assertEqual(len(requests), 3)
        self.assertEqual(json.loads(requests[1].data), {'image': {'imagePath': self.image, 'ownerId': 'tea-owner', 'registryCredentialId': 'rgc-123'}})

    def test_existing_digest_does_not_patch(self):
        result, requests = self.execute(self.image)
        self.assertEqual(result, 0)
        self.assertEqual(len(requests), 1)

    def test_unconfirmed_update_fails(self):
        result, _ = self.execute('ghcr.io/owner/repo-srv-test:old', apply_patch=False)
        self.assertIn('cleanup refused', result)

    def test_wrong_service_url_fails_before_update(self):
        result, requests = self.execute('ghcr.io/owner/repo-srv-test:old', url='https://other.onrender.com')
        self.assertIn('does not match', result)
        self.assertEqual(len(requests), 1)


class CleanupGhcrTest(unittest.TestCase):
    digest = 'sha256:' + 'a' * 64
    old = 'sha256:' + 'b' * 64
    def execute(self, versions, linked='owner/repo', image='ghcr.io/owner/repo-srv-test', package_owner='owner'):
        calls = []
        def fake_open(request, timeout):
            calls.append((request.get_method(), request.full_url))
            if request.get_method() == 'DELETE':
                r = Response(None)
                r.read = lambda: b''
                return r
            if request.full_url.endswith('/users/owner'):
                return Response({'type': 'User'})
            if '/versions?' in request.full_url:
                return Response(versions)
            return Response({'name': 'repo-srv-test', 'owner': {'login': package_owner},
                             'repository': {'full_name': linked} if linked else None})
        env = {'GH_TOKEN': 'token', 'GITHUB_REPOSITORY': 'owner/repo', 'IMAGE_REPOSITORY': image,
               'IMAGE_DIGEST': self.digest, 'RENDER_SERVICE_ID': 'srv-test', 'GITHUB_API_URL': 'https://api.github.com'}
        with patch.dict(os.environ, env), patch('urllib.request.urlopen', side_effect=fake_open), redirect_stdout(io.StringIO()):
            try:
                runpy.run_path(str(ROOT / 'cleanup-ghcr.py'), run_name='__main__')
            except SystemExit as exc:
                return exc.code, calls
        return 0, calls

    def test_keeps_deployed_digest_and_deletes_only_old(self):
        result, calls = self.execute([{'id': 1, 'name': self.digest}, {'id': 2, 'name': self.old}])
        self.assertEqual(result, 0)
        self.assertTrue(any(method == 'DELETE' and url.endswith('/versions/2') for method, url in calls))
        self.assertFalse(any(method == 'DELETE' and url.endswith('/versions/1') for method, url in calls))

    def test_missing_deployed_digest_never_deletes(self):
        result, calls = self.execute([{'id': 2, 'name': self.old}])
        self.assertIn('refusing cleanup', result)
        self.assertFalse(any(method == 'DELETE' for method, _ in calls))

    def test_unlinked_exact_package_can_be_cleaned(self):
        result, calls = self.execute([{'id': 1, 'name': self.digest}, {'id': 2, 'name': self.old}], linked='')
        self.assertEqual(result, 0)
        self.assertTrue(any(method == 'DELETE' and url.endswith('/versions/2') for method, url in calls))

    def test_package_linked_elsewhere_never_deletes(self):
        result, calls = self.execute([{'id': 1, 'name': self.digest}], linked='other/repo')
        self.assertIn('linked to another repository', result)
        self.assertFalse(any(method == 'DELETE' for method, _ in calls))

    def test_wrong_owner_never_deletes(self):
        result, calls = self.execute([{'id': 1, 'name': self.digest}], package_owner='other')
        self.assertIn('owner or name does not match', result)
        self.assertFalse(any(method == 'DELETE' for method, _ in calls))

    def test_foreign_image_is_rejected(self):
        result, calls = self.execute([], image='ghcr.io/owner/other-srv-test')
        self.assertIn('does not match', result)
        self.assertEqual(calls, [])


class SmokeTest(unittest.TestCase):
    def exercise(self, target, dedicated, wrong_borrower=False, bypass=False, config=None):
        config = config if config is not None else fixture(target)
        config['dedicated_test_db'] = dedicated
        if bypass:
            config['bypass_secret_name'] = 'TEST_BYPASS'
        else:
            config.pop('bypass_secret_name', None)
        calls, state = [], {'item': None, 'loan': None}
        headers_seen = []
        api = config['verification']['api_path']
        def fake_open(request, timeout):
            method, url = request.get_method(), request.full_url
            calls.append((method, url))
            headers_seen.append((url, request.get_header('X-vercel-protection-bypass')))
            if method == 'GET' and url.endswith(api):
                return Response([state['item']] if state['item'] else [])
            if method == 'GET':
                response = Response(None)
                response.read = lambda: b'<app-root></app-root>'
                return response
            if method == 'POST' and url.endswith(api):
                data = json.loads(request.data)
                if target == 'equipment-lending':
                    state['item'] = {'id': 'id-1', 'name': data['name'], 'borrower': None, 'loanId': None}
                else:
                    state['item'] = {'id': 'id-1', 'content': data['content']}
                return Response(state['item'].copy())
            if method == 'POST' and url.endswith('/loans'):
                state['item'].update(borrower=json.loads(request.data)['borrower'], loanId='loan-1')
                result = state['item'].copy()
                if wrong_borrower:
                    result['borrower'] = 'unexpected'
                return Response(result)
            if method == 'POST' and url.endswith('/return'):
                state['item'].update(borrower=None, loanId=None)
                return Response(state['item'].copy())
            if method == 'DELETE':
                state['item'] = None
                return Response(None, 204)
            raise AssertionError((method, url))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'deploy.json'
            path.write_text(json.dumps(config))
            variables = {'RENDER_URL': 'https://render.example', 'FRONTEND_URL': 'https://front.example', 'DEPLOY_CONFIG': str(path), 'VERCEL_BYPASS_SECRET': ' \ntest-secret\r\n ' if bypass else ''}
            with patch.dict(os.environ, variables), patch('urllib.request.urlopen', side_effect=fake_open), patch('urllib.request.build_opener', return_value=SimpleNamespace(open=fake_open)), redirect_stdout(io.StringIO()):
                if wrong_borrower:
                    with self.assertRaisesRegex(RuntimeError, 'Response did not match'):
                        runpy.run_path(str(ROOT / 'deploy-smoke.py'), run_name='__main__')
                else:
                    try: runpy.run_path(str(ROOT / 'deploy-smoke.py'), run_name='__main__')
                    except SystemExit as exc: self.assertEqual(exc.code, 0)
        return calls, state, headers_seen

    def test_present_application_smoke_configurations(self):
        for target in ('item-management', 'equipment-lending'):
            path = REPO / 'examples' / target / 'deploy.json'
            if path.is_file():
                with self.subTest(app=target):
                    config = json.loads(path.read_text())
                    self.exercise(target, config['dedicated_test_db'], config=config)

    def test_both_targets_do_not_write_without_dedicated_db(self):
        for target in ('item-management', 'equipment-lending'):
            calls, _, _ = self.exercise(target, False)
            self.assertTrue(all(method == 'GET' for method, _ in calls))

    def test_item_is_deleted(self):
        calls, state, _ = self.exercise('item-management', True)
        self.assertIn(('DELETE', 'https://front.example/api/notes/id-1'), calls)
        self.assertIsNone(state['item'])

    def test_equipment_is_lent_and_returned(self):
        calls, state, _ = self.exercise('equipment-lending', True)
        self.assertIn(('POST', 'https://front.example/api/equipment/id-1/loans'), calls)
        self.assertIn(('POST', 'https://front.example/api/equipment/id-1/loans/loan-1/return'), calls)
        self.assertIsNone(state['item']['loanId'])
        self.assertIsNone(state['item']['borrower'])

    def test_equipment_is_returned_when_lend_response_is_wrong(self):
        calls, state, _ = self.exercise('equipment-lending', True, wrong_borrower=True)
        self.assertIn(('POST', 'https://front.example/api/equipment/id-1/loans/loan-1/return'), calls)
        self.assertIsNone(state['item']['loanId'])

    def test_bypass_header_is_only_sent_to_frontend(self):
        _, _, headers = self.exercise('item-management', True, bypass=True)
        self.assertTrue(any(url.startswith('https://front.example/') for url, _ in headers))
        for url, value in headers:
            self.assertEqual(value, 'test-secret' if url.startswith('https://front.example/') else None)

    def test_without_bypass_does_not_send_header(self):
        _, _, headers = self.exercise('equipment-lending', False)
        self.assertTrue(all(value is None for _, value in headers))

    def test_missing_bypass_secret_fails_before_http(self):
        config = fixture('item-management')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'deploy.json'
            path.write_text(json.dumps(config))
            variables = {'RENDER_URL': 'https://render.example', 'FRONTEND_URL': 'https://front.example',
                         'DEPLOY_CONFIG': str(path), 'VERCEL_BYPASS_SECRET': ''}
            with patch.dict(os.environ, variables), patch('urllib.request.urlopen') as request:
                with self.assertRaisesRegex(SystemExit, 'VERCEL_AUTOMATION_BYPASS_SECRET is empty'):
                    runpy.run_path(str(ROOT / 'deploy-smoke.py'), run_name='__main__')
                request.assert_not_called()

    def test_cross_origin_redirect_never_receives_bypass(self):
        received = []
        class OtherOrigin(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append(self.headers.get('x-vercel-protection-bypass'))
                self.send_response(200)
                self.end_headers()
            def log_message(self, *_): pass
        other = ThreadingHTTPServer(('127.0.0.1', 0), OtherOrigin)
        class Frontend(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{other.server_port}/')
                self.end_headers()
            def log_message(self, *_): pass
        front = ThreadingHTTPServer(('127.0.0.1', 0), Frontend)
        for server in (front, other):
            Thread(target=server.serve_forever, daemon=True).start()
        try:
            config = fixture('item-management')
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'deploy.json'
                path.write_text(json.dumps(config))
                variables = {'RENDER_URL': 'https://render.example', 'FRONTEND_URL': f'http://127.0.0.1:{front.server_port}',
                             'DEPLOY_CONFIG': str(path), 'VERCEL_BYPASS_SECRET': 'test-secret'}
                with patch.dict(os.environ, variables), patch('urllib.request.urlopen', return_value=Response([])), redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(urllib.error.HTTPError, 'Cross-origin redirect blocked'):
                        runpy.run_path(str(ROOT / 'deploy-smoke.py'), run_name='__main__')
            self.assertEqual(received, [])
        finally:
            front.shutdown()
            other.shutdown()
            front.server_close()
            other.server_close()


class ConfigTest(unittest.TestCase):
    def test_root_application_config_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'deploy.json').write_text(json.dumps(fixture('item-management')))
            out = root / 'output'
            variables = {'CONTROL_ROOT': tmp, 'APP_PATH': '.', 'GITHUB_OUTPUT': str(out)}
            with patch.dict(os.environ, variables), redirect_stdout(io.StringIO()):
                runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')
            self.assertIn('render_service_id=srv-test', out.read_text())

    def test_present_application_configs_validate(self):
        for original in sorted((REPO / 'examples').glob('*/deploy.json')):
            with self.subTest(app=original.parent.name), tempfile.TemporaryDirectory() as tmp:
                config = json.loads(original.read_text())
                # 接続先の実値や未設定の値に依存せず、確認内容の形式を検証する。
                config.update(render_service_id='srv-test', render_url='https://item.onrender.com',
                              vercel_org_id='team_test', vercel_project_id='prj_test')
                app = Path(tmp) / 'app'
                app.mkdir()
                (app / 'deploy.json').write_text(json.dumps(config))
                variables = {'CONTROL_ROOT': tmp, 'APP_PATH': 'app', 'GITHUB_OUTPUT': str(Path(tmp) / 'out')}
                with patch.dict(os.environ, variables), redirect_stdout(io.StringIO()):
                    runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')

    def test_both_dedicated_configurations_validate(self):
        for target in ('item-management', 'equipment-lending'):
            config = fixture(target)
            config.update(render_service_id='srv-test', render_url='https://item.onrender.com',
                          vercel_org_id='team_test', vercel_project_id='prj_test', dedicated_test_db=True)
            with tempfile.TemporaryDirectory() as tmp:
                app = Path(tmp) / 'examples' / target
                app.mkdir(parents=True)
                (app / 'deploy.json').write_text(json.dumps(config))
                variables = {'CONTROL_ROOT': tmp, 'APP_PATH': f'examples/{target}', 'GITHUB_OUTPUT': str(Path(tmp) / 'out')}
                with patch.dict(os.environ, variables), redirect_stdout(io.StringIO()):
                    runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')

    def test_valid_config_outputs_application_settings(self):
        config = fixture('item-management')
        config.update(render_service_id='srv-test', render_url='https://item.onrender.com',
                      vercel_org_id='team_test', vercel_project_id='prj_test', dedicated_test_db=False)
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / 'examples' / 'item'
            app.mkdir(parents=True)
            (app / 'deploy.json').write_text(json.dumps(config))
            out = Path(tmp) / 'output'
            variables = {'CONTROL_ROOT': tmp, 'APP_PATH': 'examples/item', 'GITHUB_OUTPUT': str(out)}
            with patch.dict(os.environ, variables), redirect_stdout(io.StringIO()):
                runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')
            self.assertIn('render_service_id=srv-test', out.read_text())
            self.assertIn('dedicated_test_db=false', out.read_text())
            self.assertIn('bypass_secret_name=VERCEL_AUTOMATION_BYPASS_SECRET', out.read_text())

    def test_invalid_bypass_secret_name_is_rejected(self):
        config = fixture('item-management')
        config['bypass_secret_name'] = 'invalid-name'
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / 'item'
            app.mkdir()
            (app / 'deploy.json').write_text(json.dumps(config))
            variables = {'CONTROL_ROOT': tmp, 'APP_PATH': 'item', 'GITHUB_OUTPUT': str(Path(tmp) / 'out')}
            with patch.dict(os.environ, variables), self.assertRaisesRegex(SystemExit, 'bypass_secret_name'):
                runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')

    def test_path_traversal_is_rejected(self):
        variables = {'CONTROL_ROOT': str(REPO), 'APP_PATH': '../other', 'GITHUB_OUTPUT': '/tmp/not-used'}
        with patch.dict(os.environ, variables), self.assertRaises(SystemExit) as result:
            runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')
        self.assertIn('Invalid app path', str(result.exception.code))

    def test_placeholder_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / 'examples' / 'item-management'
            app.mkdir(parents=True)
            config = fixture('item-management')
            config['render_service_id'] = 'REPLACE_RENDER_SERVICE_ID'
            (app / 'deploy.json').write_text(json.dumps(config))
            variables = {'CONTROL_ROOT': tmp, 'APP_PATH': 'examples/item-management', 'GITHUB_OUTPUT': str(Path(tmp)/'out')}
            with patch.dict(os.environ, variables), self.assertRaises(SystemExit) as result:
                runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')
            self.assertIn('configure', str(result.exception.code))

    def test_missing_config_is_reported(self):
        variables = {'CONTROL_ROOT': str(REPO), 'APP_PATH': 'examples/missing', 'GITHUB_OUTPUT': '/tmp/not-used'}
        with patch.dict(os.environ, variables), self.assertRaises(SystemExit) as result:
            runpy.run_path(str(ROOT / 'load-deploy-config.py'), run_name='__main__')
        self.assertIn('deploy.json not found', str(result.exception.code))


class BrowserTest(unittest.TestCase):
    def test_invalid_bypass_fails_without_showing_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / 'playwright'
            module.mkdir()
            (module / 'index.js').write_text("exports.chromium={launch:async()=>{throw Error('must not launch')}};")
            variables = dict(os.environ, NODE_PATH=tmp, FRONTEND_URL='https://preview.vercel.app',
                             DEPLOY_CONFIG=str(ROOT / 'fixtures/item.json'),
                             VERCEL_BYPASS_SECRET='secret\nvalue')
            result = subprocess.run(['node', str(ROOT / 'deploy-browser.cjs')], env=variables, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('VERCEL_AUTOMATION_BYPASS_SECRET contains', result.stderr)
            self.assertNotIn('secret', result.stderr.lower().split(' contains', 1)[-1])

    def test_cookie_setup_is_only_used_when_configured(self):
        stub = '''
const expectBypass = process.env.EXPECT_BYPASS === 'yes';
let bypassCalled = false;
const context = {
  request: { get: async (url, options) => {
    if (!expectBypass || url !== process.env.FRONTEND_URL || options.maxRedirects !== 0 ||
        options.headers['x-vercel-protection-bypass'] !== 'test-secret' ||
        options.headers['x-vercel-set-bypass-cookie'] !== 'true') throw Error('bad bypass request');
    bypassCalled = true;
    return { ok: () => false, status: () => 307 };
  } },
  newPage: async () => ({
    goto: async () => { if (expectBypass !== bypassCalled) throw Error('cookie setup mismatch'); },
    getByRole: () => ({ waitFor: async () => {} })
  })
};
exports.chromium = { launch: async () => ({ newContext: async () => context, close: async () => {} }) };
'''
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / 'playwright'
            module.mkdir()
            (module / 'index.js').write_text(stub)
            configs = (
                ({'bypass_secret_name': 'TEST_BYPASS_SECRET', 'verification': {'heading': '見出し'}}, True),
                ({'verification': {'heading': '見出し'}}, False),
            )
            for config, bypass in configs:
                config_path = Path(tmp) / ('config-with-bypass.json' if bypass else 'config-without-bypass.json')
                config_path.write_text(json.dumps(config))
                variables = dict(os.environ, NODE_PATH=tmp, FRONTEND_URL='https://preview.vercel.app',
                                 DEPLOY_CONFIG=str(config_path),
                                 VERCEL_BYPASS_SECRET=' \ntest-secret\r\n ', EXPECT_BYPASS='yes' if bypass else 'no')
                result = subprocess.run(['node', str(ROOT / 'deploy-browser.cjs')], env=variables, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('test-secret', result.stdout + result.stderr)


if __name__ == '__main__': unittest.main()
