"""Check the packaged backend with isolated metadata, without model or target calls."""
from __future__ import annotations

import argparse
import json
import os
import select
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
            assert call('testing.capabilities')['native']['available']
            project = call('projects.save', {'name': 'Packaged fixture', 'scope': ['https://bundle.example.test/'], 'authorization': 'Temporary metadata fixture'})
            store = Store(root)
            kinds = ['artex_chat_request', 'testing_request', 'testing_start']
            for kind in kinds:
                store.put(kind, {'project_id': project['id']})
            call('projects.delete', {'id': project['id']})
            assert not any(store.list(kind) for kind in kinds), 'Packaged receipt cleanup is stale'
            print('PASS: packaged backend RPC, Hinoki metadata, bundled guide, testing capabilities and project receipt cleanup.')
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    main()
