"""Live output through the controller API and the real Pi stdout relay."""

import asyncio
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys

import httpx
import pytest

from legion.client import Client
from legion.controller.spawn import agent_token
from legion.harbor.agent import read_turn
from legion.harbor.harnesses.pi_live import read_spool, relay_command, remote_read_command
from legion.live_view import RollingView, render
from legion.streaming import LiveBuffer

from .conftest import HARBOR, make_spec


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_four_agents_stream_before_turn_completion_and_detach(tiny):
    tiny.legion('launch', tiny.spec(replicas=4, env='TINY_LIVE: "1"'), '--skip-preflight')
    names = tiny.names('writer', 4)
    api = Client()
    for name in names:
        tiny.legion('prompt', name, 'one')
        tiny.turns(name, 1)
    # Attach during a held turn. The real workers retain output even without viewers.
    for name in names:
        tiny.legion('prompt', name, '[hold]')
    tiny.wait(lambda: all(tiny.agent(n)['state'] == 'working' for n in names))
    one = api.live_subscribe('tiny')
    two = api.live_subscribe('tiny', [names[0]])
    cursor, epoch, rows = 0, one['epoch'], []
    try:
        for _ in range(20):
            page = api.live_poll('tiny', one['id'], cursor, epoch, wait=1)
            rows.extend(page['records'])
            cursor = page['next']
            if {r['agent'] for r in rows if r['kind'] == 'text'} == set(names):
                break
        assert {r['agent'] for r in rows if r['kind'] == 'text'} == set(names)
        assert {'reasoning', 'tool_call', 'tool_result'} <= {r['kind'] for r in rows}
        assert all(tiny.agent(n)['turns'] == 1 for n in names)
        page = api.live_poll('tiny', two['id'], wait=1)
        assert page['records'] and {r['agent'] for r in page['records']} == {names[0]}
        api.live_detach('tiny', one['id'])
        one = api.live_subscribe('tiny')
        assert api.live_poll('tiny', one['id'], wait=1)['records']
        # A real standalone CLI viewer filters reasoning and handles Ctrl-C as detach.
        capture = tiny.root / 'live-view.jsonl'
        with capture.open('w') as output:
            viewer = subprocess.Popen(
                [sys.executable, '-m', 'legion.cli', 'status', 'tiny', '--stream',
                 '--json', '--no-reasoning'], stdout=output, stderr=output)
            try:
                tiny.wait(lambda: 'tool_result' in capture.read_text())
                viewer.send_signal(signal.SIGINT)
                assert viewer.wait(timeout=5) == 0
            finally:
                if viewer.poll() is None:
                    viewer.terminate()
                    viewer.wait(timeout=5)
        assert all(json.loads(line)['kind'] != 'reasoning' for line in capture.read_text().splitlines())
        if os.name == 'posix':
            import pty  # optional POSIX terminal boundary, used only by this viewer check

            for mode in ('quit_key', 'terminate'):
                master, slave = pty.openpty()
                terminal = bytearray()
                os.set_blocking(master, False)
                viewer = subprocess.Popen(
                    [sys.executable, '-m', 'legion.cli', 'status', 'tiny', '--stream', '--lines', '4'],
                    stdin=slave, stdout=slave, stderr=slave,
                    env={**os.environ, 'COLUMNS': '80', 'LINES': '10',
                         'LEGION_LIVE_EMBEDDED': '1' if mode == 'quit_key' else '0'})

                def received(master=master, terminal=terminal):
                    try:
                        while chunk := os.read(master, 65536):
                            terminal.extend(chunk)
                    except (BlockingIOError, OSError):
                        pass  # no bytes yet, or the terminal closed after viewer exit
                    return b'tool_result' in terminal

                try:
                    tiny.wait(received)
                    if mode == 'quit_key':
                        os.write(master, b'q')
                    else:
                        viewer.terminate()  # driver cleanup uses SIGTERM
                    assert viewer.wait(timeout=5) == 0
                    received()
                    assert b'\x1b[?1049h' in terminal and b'\x1b[?1049l' in terminal
                    assert b'\x1b[?25h' in terminal  # cursor restored on detach
                    if mode == 'quit_key':
                        assert b'Ctrl-C stops run' in terminal
                        assert b'Live view closed; experiment continues.' in terminal
                finally:
                    if viewer.poll() is None:
                        viewer.terminate()
                        viewer.wait(timeout=5)
                    os.close(master)
                    os.close(slave)
    finally:
        api.live_detach('tiny', one['id'])
        api.live_detach('tiny', two['id'])
    assert all(tiny.agent(n)['state'] == 'working' for n in names)
    tiny.legion('stop', 'tiny', '--interrupt')
    tiny.legion('stop', 'tiny', '--delete', '--yes')


def test_rolling_actions_coalesce_bound_history_and_fit_terminal():
    view = RollingView('demo', lines=3)
    for text in ('hello ', 'world'):
        view.add({'agent': 'a', 'kind': 'text', 'payload': {'text': text}})
    assert 'hello world' in view.frame(100, 10)
    for i in range(1000):
        view.add({'agent': 'a', 'kind': 'tool_call',
                  'payload': {'name': 'bash', 'text': f'command-{i}'}})
    frame = view.frame(100, 10)
    assert 'command-996' not in frame and 'command-999' in frame
    view.add({'agent': 'a', 'kind': 'tool_result',
              'payload': {'text': '\x1b[2J' + '界' * 10000 + 'latest'}})
    frame = view.frame(60, 6)
    assert 'latest' in frame and '\x1b' not in frame
    assert len(frame.splitlines()) <= 6
    assert len(view.frame(20, 1).splitlines()) == 1
    for line in frame.splitlines():
        assert sum(2 if c == '界' else 1 for c in line) < 60


async def test_live_api_multiple_viewers_reconnect_ownership_and_reset(client, store, tick, app, clock):
    spec = make_spec(researcher={'replicas': 4, 'agents_per_worker': 4})
    assert (await client.put('/swarms/demo', json=spec.model_dump(mode='json'))).status_code == 200
    tick()
    worker = store.list_workers('demo')[0]
    names = [a['name'] for a in store.list_agents('demo')]
    path = '/swarms/demo/live/subscriptions'
    first = (await client.post(path, json={})).json()
    second = (await client.post(path, json={'agents': [names[1]]})).json()
    params = {'incarnation': worker['incarnation']}
    wp = f"/workers/{worker['id']}/live"
    assert len((await client.get(wp + '/subscriptions', params=params)).json()['subscriptions']) == 2
    records = [{'agent': name, 'epoch': 'source', 'seq': i + 1, 'kind': 'text',
                    'payload': {'text': f'part-{i}'}, 'trial': 'trial', 'turn': 'turn'}
               for i, name in enumerate(names)]
    body = {'epoch': first['epoch'], 'records': records}
    assert (await client.post(wp + '/output', params=params, json=body)).json()['ok']
    # A retried batch is deduplicated; one viewer never consumes another viewer's output.
    assert (await client.post(wp + '/output', params=params, json=body)).json()['ok']
    page = (await client.get(path + '/' + first['id'], params={'wait': 0})).json()
    assert [r['agent'] for r in page['records']] == names
    filtered = (await client.get(path + '/' + second['id'], params={'wait': 0})).json()
    assert [r['agent'] for r in filtered['records']] == [names[1]]
    assert (await client.get(path + '/' + first['id'], params={
        'after': page['next'], 'epoch': page['epoch'], 'wait': 0})).json()['records'] == []
    assert (await client.post(wp + '/output', params={'incarnation': 'stale'},
                              json=body)).status_code == 409
    bad = {'epoch': first['epoch'], 'records': [{**records[0], 'agent': 'unowned'}]}
    assert (await client.post(wp + '/output', params=params, json=bad)).status_code == 403
    reset = (await client.get(path + '/' + first['id'], params={
        'epoch': 'previous-controller', 'after': 10000, 'wait': 0})).json()
    assert reset['reset'] and len(reset['records']) == 4
    # Scoped credentials are explicitly refused; knowledge of a subscription ID is insufficient.
    token = agent_token(store, names[0], 'demo', 0)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://t') as anon:
        assert (await anon.get(path + '/' + first['id'])).status_code == 401
        assert (await anon.get(path + '/' + first['id'], headers={
            'Authorization': f'Bearer {token}'})).status_code == 403
    await client.delete(path + '/' + first['id'])
    assert (await client.get(path + '/' + first['id'])).status_code == 404
    assert (await client.get(path + '/' + second['id'], params={'wait': 0})).status_code == 200
    await client.delete(path + '/' + second['id'])
    third = (await client.post(path, json={})).json()
    assert third['epoch'] != first['epoch']
    assert (await client.post(wp + '/output', params=params, json=body)).json()['reset']
    clock.advance(31)
    assert (await client.get(path + '/' + third['id'], params={'wait': 0})).status_code == 404
    assert (await client.get(wp + '/subscriptions', params=params)).json()['subscriptions'] == []


@pytest.mark.parametrize('config', [
    {'harness': 'codex'}, {'harness': 'claude-code'},
    {'environment': {'backend': 'e2b'}}, {'environment': {'backend': 'hf-sandbox'}},
])
async def test_live_rejects_unsupported(client, config, monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "fake-model-key")
    spec = make_spec(researcher={'harbor': {**HARBOR, 'config': {**HARBOR['config'], **config}}})
    applied = await client.put('/swarms/demo', json=spec.model_dump(mode='json'))
    assert applied.status_code == 200, applied.text
    r = await client.post('/swarms/demo/live/subscriptions', json={})
    assert r.status_code == 409 and 'Pi on Docker or Podman' in r.text


def test_live_ring_bounds_gaps_epochs_and_reasoning():
    ring = LiveBuffer(limit=1024)
    for i in range(40):
        ring.append('text', {'text': str(i) * 100}, agent='a')
    assert ring.bytes <= 1024
    page = ring.read()
    assert page['gap']
    assert [r['seq'] for r in page['records']] == sorted(r['seq'] for r in page['records'])
    assert ring.read(page['next'])['records'] == []
    assert ring.read(10000, 'old-controller')['reset']
    ring.ttl = -1
    assert ring.read()['records'] == []
    assert render({'kind': 'reasoning', 'payload': {'text': 'hidden'}}, False) is None
    assert render({'kind': 'reasoning', 'payload': {'text': 'hidden'}}, False, True) is None
    assert '\x1b' not in render({'kind': 'text', 'payload': {'text': '\x1b[2Jhello\r'}})


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
@pytest.mark.parametrize('nvm_only', [False, True])
async def test_pi_relay_incremental_tool_activity_and_accounting(tmp_path, nvm_only):
    env = dict(os.environ)
    if nvm_only:
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'bash').symlink_to(shutil.which('bash'))
        nvm = tmp_path / 'nvm'
        nvm.mkdir()
        (nvm / 'node').symlink_to(shutil.which('node'))
        (nvm / 'nvm.sh').write_text(f'export PATH={shlex.quote(str(nvm))}:$PATH\n')
        env.update(PATH=str(bin_dir), NVM_DIR=str(nvm))
    spool = tmp_path / 'live'
    process = await asyncio.create_subprocess_exec(
        *shlex.split(relay_command(spool)), env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    lines = []

    async def send(event):
        line = json.dumps(event, separators=(',', ':')) + '\n'
        lines.append(line)
        process.stdin.write(line.encode())
        await process.stdin.drain()

    async def collected():
        for _ in range(200):
            page = await asyncio.to_thread(read_spool, spool, 0)
            if any(r['kind'] == 'text' for r in page['records']):
                return page['records']
            await asyncio.sleep(0.01)
        raise AssertionError('no incremental output before turn completion')

    try:
        await send({'type': 'message_start'})
        await send({'type': 'message_update', 'assistantMessageEvent': {
            'type': 'thinking_delta', 'contentIndex': 0, 'delta': 'thinking'}})
        await send({'type': 'message_update', 'assistantMessageEvent': {
            'type': 'text_delta', 'contentIndex': 1, 'delta': 'hello'}})
        rows = await collected()
        assert process.returncode is None
        assert [r['payload']['text'] for r in rows if r['kind'] == 'text'] == ['hello']
        # The bounded remote read uses the same cursor, and works with NVM-only Node.
        reader = await asyncio.create_subprocess_exec(
            *shlex.split(remote_read_command(spool, rows[-1]['seq'])), env=env,
            stdout=asyncio.subprocess.PIPE)
        remote, _ = await reader.communicate()
        assert json.loads(remote)['records'] == []
        await send({'type': 'tool_execution_start', 'toolName': 'bash',
                    'toolCallId': 't1', 'args': {'command': 'ls'}})
        await send({'type': 'tool_execution_update', 'toolCallId': 't1',
                    'partialResult': {'content': [{'type': 'text', 'text': 'one'}]}})
        await send({'type': 'tool_execution_end', 'toolCallId': 't1',
                    'result': {'content': [{'type': 'text', 'text': 'one two'}]}})
        await send({'type': 'message_end', 'message': {'role': 'assistant',
                    'content': [{'type': 'thinking', 'thinking': 'thinking'},
                                {'type': 'text', 'text': 'hello world'}],
                    'usage': {'input': 1000, 'output': 100, 'reasoning': 20}}})
        process.stdin.close()
        stdout, stderr = await process.communicate()
        assert process.returncode == 0, stderr.decode()
        assert stdout.decode() == ''.join(lines)
        rows = read_spool(spool, 0)['records']
        assert ''.join(r['payload']['text'] for r in rows if r['kind'] == 'text') == 'hello world'
        assert ''.join(r['payload']['text'] for r in rows if r['kind'] == 'tool_result') == 'one two'
        output = tmp_path / 'pi.txt'
        output.write_text(''.join(line for line in lines if '"type":"message_update"' not in line))
        messages, usage = read_turn(output)
        assert len(messages) == 1 and usage.input == 1000 and usage.output == 100
        assert usage.reasoning == 20
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
async def test_pi_spool_rollover_and_relay_failure_preserve_output(tmp_path):
    for failure in (False, True):
        spool = tmp_path / str(failure)
        if failure:
            spool.write_text('unwritable spool: a file occupies its path')
        process = await asyncio.create_subprocess_exec(
            *shlex.split(relay_command(spool)), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        event = {'type': 'message_update', 'assistantMessageEvent': {
            'type': 'text_delta', 'contentIndex': 0, 'delta': 'a' * (5 * 1024 * 1024)}}
        raw = (json.dumps(event) + '\n').encode()
        stdout, stderr = await process.communicate(raw)
        assert process.returncode == 0, stderr.decode()
        assert stdout == raw
        if not failure:
            assert sum(p.stat().st_size for p in spool.iterdir()) <= 4 * 1024 * 1024
            assert read_spool(spool, 0)['gap']
