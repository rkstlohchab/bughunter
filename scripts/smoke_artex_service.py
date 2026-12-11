"""Verify the adapter against a real local ARTEX binary and disposable PostgreSQL.

The optional inference fixture uses a deterministic loopback model and GET
target. Everything is isolated in a temporary directory and stopped before exit.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def free_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


def main():
    import httpx
    from bughunter.artex_bridge import ArtexBridge
    from bughunter.artex_reports import ArtexReportDelivery
    from bughunter.store import Store
    from bughunter.testing_service import AssessmentService

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', required=True, type=Path)
    parser.add_argument('--inference-fixture', action='store_true',
                        help='Also exercise managed Hinoki binding and the real planner/worker loop with a loopback protocol fixture.')
    args = parser.parse_args()
    binary = args.binary.resolve()
    for command in ('initdb', 'pg_ctl', 'createdb', *(['curl'] if args.inference_fixture else [])):
        if not shutil.which(command):
            raise SystemExit('Install the required CLI tools before this optional live check: missing ' + command)
    with tempfile.TemporaryDirectory(prefix='bughunter-artex-smoke-') as directory, ExitStack() as stack:
        root = Path(directory)
        fixture = None
        if args.inference_fixture:
            from artex_inference_fixture import KEY, MODEL, inference_fixture
            fixture = stack.enter_context(inference_fixture())
        pgdata = root / 'pg'
        pg_port, api_port = free_port(), free_port()
        service = None
        pg_started = False
        try:
            subprocess.run(['initdb', '-D', str(pgdata), '-A', 'trust', '-U', 'artex', '--no-locale', '--encoding=UTF8'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            subprocess.run(['pg_ctl', '-D', str(pgdata), '-l', str(root / 'postgres.log'), '-o',
                f'-h 127.0.0.1 -p {pg_port} -k {root} -c shared_buffers=16MB -c max_connections=30', '-w', 'start'],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            pg_started = True
            subprocess.run(['createdb', '-h', '127.0.0.1', '-p', str(pg_port), '-U', 'artex', 'artex'], check=True)
            environment = {key: value for key, value in os.environ.items()
                           if not key.startswith('ARTEX_') and key not in {'OPENAI_API_KEY', 'ANTHROPIC_API_KEY'}}
            environment.update(ARTEX_PG_DSN=f'postgres://artex@127.0.0.1:{pg_port}/artex?sslmode=disable',
                ARTEX_CONFIG=str(root / 'config.json'), ARTEX_JWT_KEY_DIR=str(root / 'keys'),
                ARTEX_SKILL_DIR=str(root / 'skills'), ARTEX_UPDATE_CHECK='0', GOMAXPROCS='2',
                ARTEX_TASK_BUDGET_TURNS='20', ARTEX_INTENT_BUDGET_TURNS='8')
            (root / 'skills').mkdir()
            log = root / 'artex.log'
            with log.open('w') as output:
                service = subprocess.Popen([str(binary), '-addr', f'127.0.0.1:{api_port}',
                    '-data', str(root / 'data'), '-proxy', ''], cwd=root, env=environment,
                    stdout=output, stderr=subprocess.STDOUT)
                origin = f'http://127.0.0.1:{api_port}'
                with httpx.Client(base_url=origin, trust_env=False, timeout=5) as client:
                    for _ in range(100):
                        if service.poll() is not None:
                            raise RuntimeError('ARTEX exited before readiness; inspect the upstream startup configuration.')
                        try:
                            if client.get('/api/ready').status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(.1)
                    else:
                        raise RuntimeError('ARTEX did not become ready in ten seconds.')
                    match = re.search(r'Setup token for the /setup page:\s*([a-f0-9]+)', log.read_text())
                    if not match:
                        raise RuntimeError('The upstream setup token was not emitted.')
                    response = client.post('/api/auth/init', json={'password': secrets.token_urlsafe(24), 'setup_token': match[1]})
                    response.raise_for_status()
                    token = response.json()['token']
                    os.environ['ARTEX_API_URL'], os.environ['ARTEX_API_TOKEN'] = origin, token
                    os.environ.pop('ARTEX_CA_BUNDLE', None)
                    store = Store(root / 'workbench')
                    store.put('project', {'id': 'smoke', 'name': 'Local adapter smoke', 'authorization': 'Disposable local metadata test',
                        'scope': [origin + '/fixture'], 'exclusions': [], 'read_only_paths': ['/fixture']})
                    bridge = ArtexBridge(SimpleNamespace(store=store))
                    assert bridge.probe()['ready']['ready'] is True
                    assert isinstance(bridge.profiles(), list)
                    assert isinstance(bridge.tasks(), list)
                    catalog = AssessmentService(SimpleNamespace(store=store, artex=bridge)).tools(limit=5)
                    assert catalog['total'] > 0 and all(item.get('schema') is not None for item in catalog['items'])
                    link = bridge.launch('smoke', 'Record a fixture-only integration result without visiting targets or invoking tools.', 'live_smoke_request_001')
                    assert bridge.task(link['id'])['task']['id'] == link['task_id']
                    for resource in ('activity', 'findings', 'graph', 'assets', 'coverage', 'approvals'):
                        bridge.resource(link['id'], resource)
                    assert isinstance(bridge.pending(link['id']), list)
                    assert bridge.export(link['id'])['content']
                    bridge.control(link['id'], 'pause')
                    assert bridge.task(link['id'])['task']['status'] == 'paused'
                    print('PASS: real ARTEX setup/auth, readiness, profiles, live tool catalog, task creation/status, activity, findings, both graphs, coverage, approvals, report and pause.')
                    if fixture:
                        store.put('project', {'id': 'inference', 'name': 'Loopback worker check',
                            'authorization': 'Disposable loopback integration fixture',
                            'scope': [fixture.target], 'exclusions': [], 'allow_private': True})
                        store.set_setting('settings', {'provider': 'hinoki', 'model': MODEL,
                            'api_base_url': fixture.origin + '/v1', 'local_only': False})
                        with patch('bughunter.artex_bridge.keyring.get_password', return_value=KEY):
                            bound = bridge.launch('inference', 'Read the one public fixture URL once, calculate its SHA256 digest locally and record the observed tool output; do not visit other targets.',
                                'live_hinoki_fixture_001', timeout_seconds=60)
                            again = bridge.launch('inference', 'Read the one public fixture URL once, calculate its SHA256 digest locally and record the observed tool output; do not visit other targets.',
                                'live_hinoki_fixture_001', timeout_seconds=60)
                            reused = bridge._hinoki_profile(store.setting('settings'), bridge.config())
                        assert again['id'] == bound['id'] and bound['inference']['model'] == MODEL
                        assert reused == bound['inference']
                        remote = bridge.task(bound['id'])['task']
                        assert [str(value) for value in remote['llm_profile_ids']] == [bound['inference']['profile_id']]
                        chat = store.put('chat', {'project_id': 'inference', 'messages': [
                            {'role': 'assistant', 'content': 'Fixture assessment started.', 'artex_task': bound}]})
                        delivery = ArtexReportDelivery(SimpleNamespace(store=store, artex=bridge))
                        stack.callback(delivery.close)
                        delivery.start()
                        deadline = time.monotonic() + 40
                        while time.monotonic() < deadline:
                            graph = bridge.resource(bound['id'], 'graph')
                            facts = [node for node in graph.get('nodes', []) if node.get('type') == 'fact']
                            messages = store.get('chat', chat['id'])['messages']
                            reports = [message for message in messages if message.get('source') == 'artex_report']
                            if fixture.target_reads and fixture.digest in json.dumps(facts) and reports:
                                break
                            if fixture.errors:
                                raise RuntimeError('Inference fixture failed: ' + '; '.join(fixture.errors))
                            time.sleep(.2)
                        else:
                            raise RuntimeError('No completed worker result and delivered report within 40 seconds; fixture steps: ' +
                                               json.dumps(fixture.requests))
                        assert {'goals', 'planner', 'worker'} <= {item['role'] for item in fixture.requests}
                        assert any(item['tool'] == 'Bash' for item in fixture.requests)
                        assert len(reports) == 1 and reports[0]['artex_report']['status'] == 'done'
                        saved_report = delivery.export(chat['id'], reports[0]['artex_report']['delivery_id'])
                        assert saved_report['content'] and saved_report == bridge.export(bound['id'])
                        delivery.tick(force=True)
                        assert len([message for message in store.get('chat', chat['id'])['messages'] if message.get('source') == 'artex_report']) == 1
                        delivery.close()
                        print('PASS: managed Hinoki profile, task binding/idempotency, real goal decomposition, planner dispatch, worker GET and calculated digest, proven goal completion, automatic report delivery to Chat and cached report download.')
                        print('Inference was a deterministic loopback fixture. Live Hinoki account access and offensive scanner behavior were not tested.')
                    else:
                        print('No inference provider or target tools were configured. Scanner/model execution was not tested.')
        finally:
            if service is not None and service.poll() is None:
                service.terminate()
                try:
                    service.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    service.kill()
                    service.wait(timeout=5)
            if pg_started:
                subprocess.run(['pg_ctl', '-D', str(pgdata), '-m', 'fast', '-w', 'stop'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


if __name__ == '__main__':
    main()
