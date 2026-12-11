"""Check the packaged backend with isolated metadata, without model or target calls."""
from __future__ import annotations

import argparse
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def main():
    from bughunter.store import Store
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, default=ROOT / 'src-tauri/target/release/bundle/macos/BugHunterClaudex.app/Contents/MacOS/bughunter-backend')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='bughunter-bundle-smoke-') as root, tempfile.TemporaryFile() as errors:
        environment = {key: value for key, value in os.environ.items() if not key.startswith('ARTEX_')}
        process = subprocess.Popen([str(args.binary.resolve()), '--stdio', '--data-dir', root],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, env=environment)
        counter = 0

        def call(method, params=None):
            nonlocal counter
            counter += 1
            process.stdin.write(json.dumps({'id': counter, 'method': method, 'params': params or {}}) + '\n')
            process.stdin.flush()
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if not select.select([process.stdout], [], [], max(.1, deadline - time.monotonic()))[0]:
                    break
                line = process.stdout.readline()
                if not line:
                    errors.seek(0)
                    raise RuntimeError('Packaged backend exited: ' + errors.read().decode(errors='replace')[-1500:])
                try:
                    response = json.loads(line)
                except ValueError:
                    continue
                if response.get('id') != counter:
                    continue
                if 'error' in response:
                    raise RuntimeError(method + ': ' + response['error']['message'])
                return response['result']
            raise RuntimeError('Packaged backend did not answer ' + method)

        try:
            assert call('settings.hinoki')['delivery'] == 'hosted_api'
            assert 'ARTEX and Hinoki' in call('testing.guide', {'limit': 5})['text']
            capabilities = call('testing.capabilities')
            assert capabilities['native']['available']
            qa = capabilities['routine_qa']
            assert 'json_response' in qa['checks'] and qa['runtime']['logical_cpus'] > 0
            assert call('system.status')['qa_auto_install_browser'] is False
            assert call('settings.qa_browser', {'enabled': True})['enabled'] is True
            assert call('testing.capabilities')['routine_qa']['automatic_browser_setup'] is True
            store = Store(root)
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            call('settings.save', {'gateway_port': port})
            store.set_setting('gateway_runtime', {'port': port, 'pid': -1})
            proof = call('website.audit.verify_gateway')
            assert proof['protocols'] == ['http', 'https'] and proof['verified']
            assert store.list('traffic') == []
            project = call('projects.save', {'name': 'Packaged fixture', 'scope': ['https://bundle.example.test/'], 'authorization': 'Temporary metadata fixture'})
            kinds = ['artex_chat_request', 'testing_request', 'testing_start', 'website_qa_request']
            for kind in kinds:
                store.put(kind, {'project_id': project['id']})
            call('projects.delete', {'id': project['id']})
            assert not any(store.list(kind) for kind in kinds), 'Packaged receipt cleanup is stale'
            print('PASS: packaged backend, Hinoki metadata, QA settings, HTTP and HTTPS gateway probes, and project receipt cleanup.')
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    main()
