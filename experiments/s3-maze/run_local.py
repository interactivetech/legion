"""Manual local maze pilot: preparation, smoke checks, then matched search conditions."""
import argparse
import asyncio
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import study
import yaml
from huggingface_hub import snapshot_download
from maze_analysis import analyze, finished, smoke_ok
from msgboard.client import BoardError

from legion.client import Client, ClientError
from legion.current import read_current
from legion.harbor.builtin.resources.message_board import Resource
from legion.harbor.spec import Spec
from legion.ops import SpecError, end_local

HERE = Path(__file__).resolve().parent
REPO = 'HuggingFaceSwarms/s3-maze'
REV = '0dfa43b3a7e996f3abdf6fa9286d900dfd128998'
TREES = ['maze-t01', 'maze-t09', 'maze-t17']
CONDITIONS = [('solo', 1), ('independent', 2), ('independent', 4),
              ('cooperative', 2), ('cooperative', 4)]
PROTOCOL = {'version': 1, 'repo': REPO, 'revision': REV, 'trees': TREES,
            'conditions': CONDITIONS, 'search_seconds': 360, 'moves_per_agent': 210,
            'model': 'qwen3.8-27b', 'endpoint': 'http://100.36.106.121:8001/v1',
            'readiness_seconds': 180, 'search_turn_seconds': 420, 'model_calls_per_turn': 150}
DIAGNOSTIC = {**PROTOCOL, 'version': 2, 'diagnostic': True,
              'max_output_tokens': 32768, 'request_timeout_seconds': 1200,
              'reasoning_effort': 'low', 'search_seconds': 1800,
              'readiness_seconds': 900, 'search_turn_seconds': 1860,
              'worker_turn_seconds': 1980, 'run_timeout_seconds': 4200}
SEARCH = ('Start searching now. Explore until the exit or your move budget is exhausted. '
          'Use scripts if helpful. Do not wait for more prompts. End your turn when done.')


def save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def command(folder, env, *args, timeout=120):
    with (folder / 'driver.log').open('ab') as log:
        subprocess.run([sys.executable, '-m', 'legion.cli', *args], cwd=folder, env=env,
                       stdout=log, stderr=log, timeout=timeout, check=True)


def configuration(tree, agents, cooperative, board_url='http://127.0.0.1:1', protocol=None):
    env = {'TREE': tree, 'N': str(agents)}
    spec = Spec.load(HERE / 'local.yaml', env=env)
    data = spec.model_dump(mode='json')
    if protocol and protocol.get('diagnostic'):
        data['inference']['max_output_tokens'] = protocol['max_output_tokens']
        data['inference']['request_timeout_seconds'] = protocol['request_timeout_seconds']
        data['workers']['turn_timeout'] = f"{protocol['worker_turn_seconds']}s"
        data['limits']['run_timeout_seconds'] = protocol['run_timeout_seconds']
        data['loop']['while']['until'] = '60m'
    if protocol and protocol.get('reasoning_effort') is not None:
        data['inference']['reasoning_effort'] = protocol['reasoning_effort']
    if protocol and protocol.get('study'):
        data['inference']['max_working'] = agents
        data['workers']['agents_per_worker'] = agents
        data['workers']['max_working_per_worker'] = agents
        if protocol.get('engineering'):
            data['stop_on_success'] = False
    text = (HERE / 'local-team.md').read_text()
    if cooperative:
        text += '\n' + (HERE / 'local-cooperation.md').read_text()
        data['resources'] = {'message_board': {
            'url': board_url, 'token_env': 'MSGBOARD_OPERATOR_TOKEN',
            'channels': ['general'], 'wake': [],
            'rules': {'max_len': 1500, 'min_post_gap': '2s', 'max_posts': 100,
                      'max_channels': 1}}}
        data['tools'] = ['message_board.post', 'message_board.read']
    else:
        text += '\nSearch independently. No board or other communication service is available.\n'
    data['team_file'] = 'team.md'
    return data, text


def call_status(client, swarm):
    return client.swarm(swarm)['status']


def search(folder, env, swarm, agents, watch, stop, protocol, stream=False, lines=12, scroll=False):
    engineering_end = (time.monotonic() + protocol['engineering_allowance_seconds']
                       if protocol.get('engineering') else float('inf'))
    watcher = None
    log = None
    client = None
    phase = 'setup'
    deadline_hit = False
    search_started = None
    lifecycle = {'phase': 'initialization', 'settings': protocol, 'initialization_started_at': time.time()}
    save(folder / 'phase.json', lifecycle)
    print(f"Initialization: {swarm}; settings={json.dumps(protocol)}", flush=True)
    try:
        command(folder, env, 'launch', str(folder / 'spec.yaml'), '--strict')
        info = read_current(folder / '.legion/current')
        if not info:
            raise RuntimeError('Controller discovery failed')
        connection = dict(env, LEGION_URL=info['url'], LEGION_TOKEN=info['token'])
        client = Client(connection)
        if watch:
            log = (folder / 'watch.log').open('ab')
            watcher = subprocess.Popen(
                [sys.executable, '-m', 'legion.cli', 'status', swarm,
                 *(['--stream', '--lines', str(lines), *(['--scroll'] if scroll else [])]
                   if stream else ['--events', '--follow'])],
                cwd=folder, env=dict(connection, PYTHONUNBUFFERED='1', LEGION_LIVE_EMBEDDED='1'),
                stderr=log)
        setup_end = min(time.monotonic() + protocol['readiness_seconds'],
                        engineering_end - protocol['search_seconds'])
        next_report = 0
        while time.monotonic() < setup_end:
            if watch and time.monotonic() >= next_report:
                print(f'Initialization: {setup_end - time.monotonic():.0f}s remaining', flush=True)
                next_report = time.monotonic() + 15
            if stop.is_set():
                raise RuntimeError('Operator interrupted setup')
            rows = client.agents(swarm)
            if any(a['state'] in ('dead', 'stuck') for a in rows):
                raise RuntimeError('Agent failed during readiness')
            if len(rows) == agents and all(a['state'] == 'idle' and a['turns'] >= 1 for a in rows):
                break
            time.sleep(1)
        else:
            raise RuntimeError('Readiness deadline exceeded')
        phase = 'search'
        search_started = time.time()
        lifecycle.update(phase=phase, search_started_at=search_started,
                         search_deadline_at=search_started + protocol['search_seconds'])
        save(folder / 'phase.json', lifecycle)
        prompt = SEARCH
        if protocol.get('engineering'):
            prompt = ('Read the shared board, then post a brief acknowledgement with your name. '
                      'Do this even if another agent has already found the exit. ' + SEARCH)
        admission = client.prompt_type(swarm, 'agent', prompt,
                                       timeout=f"{protocol['search_turn_seconds']}s")
        lifecycle['prompt_admission'] = admission
        lifecycle['observed_peak_working'] = 0
        save(folder / 'phase.json', lifecycle)
        end = min(time.monotonic() + protocol['search_seconds'], engineering_end)
        while time.monotonic() < end:
            if watch and time.monotonic() >= next_report:
                print(f'Search: {end - time.monotonic():.0f}s remaining', flush=True)
                next_report = time.monotonic() + 15
            if stop.is_set():
                break
            bundles = list((folder / '.legion').glob('*/run.json'))
            if bundles:
                break
            status = call_status(client, swarm)
            save(folder / 'status.json', status)
            if status.get('success') and not protocol.get('engineering'):
                break
            rows = client.agents(swarm)
            lifecycle['observed_peak_working'] = max(lifecycle['observed_peak_working'],
                                                      sum(a['state'] == 'working' for a in rows))
            if any(a['state'] in ('stuck', 'dead', 'unknown') for a in rows):
                raise RuntimeError('Agent or endpoint failed during search')
            if all(a['state'] == 'idle' and a['turns'] >= 2 for a in rows):
                break
            time.sleep(1)
        else:
            deadline_hit = True
    except BaseException as exc:
        lifecycle.update(failure_at=time.time(), error=f'{type(exc).__name__}: {exc}')
        if not stop.is_set():
            print(f"Terminal error: {lifecycle['error']}", flush=True)
        raise
    finally:
        lifecycle.update(stop_requested_at=time.time(),
                         stop_reason='operator_interrupt' if stop.is_set() else
                         'failure' if lifecycle.get('error') else
                         'search_deadline' if deadline_hit else 'search_finished')
        save(folder / 'phase.json', lifecycle)
        try:
            current = read_current(folder / '.legion/current')
            if current and not list((folder / '.legion').glob('*/run.json')):
                # End the local process without DELETE: deleting first destroys the rows
                # localrun needs for its final bundle. A pinned LEGION_URL disables the
                # CLI's local-run detection, so use the existing local lifecycle helper.
                shutdown_env = dict(env, LEGION_CURRENT=str(folder / '.legion/current'))
                shutdown_env.pop('LEGION_URL', None)
                try:
                    end_local(current, shutdown_env)
                    lifecycle['shutdown_completed_at'] = time.time()
                except BaseException as exc:
                    lifecycle.update(shutdown_error=f'{type(exc).__name__}: {exc}',
                                     shutdown_failed_at=time.time())
                    raise
                finally:
                    save(folder / 'phase.json', lifecycle)
        finally:
            if watcher is not None and watcher.poll() is None:
                watcher.terminate()
                try:
                    watcher.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    watcher.kill()
                    watcher.wait()
            if log:
                log.close()
    end = time.monotonic() + 120
    while time.monotonic() < end:
        bundles = list((folder / '.legion').glob('*/run.json'))
        if bundles:
            return bundles[0].parent, deadline_hit, search_started
        time.sleep(1)
    raise RuntimeError(f'Missing bundle after {phase}')


async def attempt(root, tree, mode, agents, number, watch, protocol, stream=False, lines=12, scroll=False):
    folder = root / f'{tree}-{mode}-n{agents}-r{number}'
    folder.mkdir(mode=0o700)
    board = None
    work = None
    stop = threading.Event()
    data = {'tree': tree, 'mode': mode, 'agents': agents, 'attempt': number,
            'outcome': 'running', 'started_at': time.time(),
            'search_seconds': protocol['search_seconds']}
    save(folder / 'attempt.json', data)
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith('LEGION_')}
        if mode == 'cooperative':
            board_dir = folder / 'board'
            board_dir.mkdir()
            board = Resource({}, state_dir=board_dir, agents=[], secrets=[])
            await board.start()
            env['MSGBOARD_OPERATOR_TOKEN'] = board.operator_token
            if watch:
                print(f'Board URL: {board.url}\nBoard token: {board.operator_token}', flush=True)
        elif watch:
            print('Independent search: board disabled', flush=True)
        spec, team = configuration(tree, agents, mode == 'cooperative', board.url if board else '', protocol)
        swarm = f'maze-{tree}-{mode}-n{agents}-r{number}'
        spec['name'] = swarm
        (folder / 'team.md').write_text(team)
        (folder / 'spec.yaml').write_text(yaml.safe_dump(spec, sort_keys=False, default_flow_style=False))
        Spec.load(folder / 'spec.yaml')
        work = asyncio.create_task(asyncio.to_thread(search, folder, env, swarm, agents, watch, stop, protocol, stream, lines, scroll))
        bundle, deadline, started = await asyncio.shield(work)
        evidence = analyze(bundle, started, protocol['search_seconds'],
                           json.loads((folder / 'phase.json').read_text()))
        save(folder / 'evidence.json', evidence)
        valid = all(a['evidence'] for a in evidence['agents'])
        outcome = 'win' if evidence['winners'] else (
            'deadline_loss' if (deadline or evidence['late_winners']) and valid else
            'loss' if valid and evidence['native_outcome'] == 'completed' else 'infrastructure_failure')
        if evidence['early_moves'] or (evidence['provider_errors'] and not evidence['winners']):
            outcome = 'infrastructure_failure'
        data.update(outcome=outcome, bundle=str(bundle), search_started_at=started,
                    deadline_hit=deadline, execution_reliability=evidence['execution_reliability'],
                    maze_outcome='win' if evidence['winners'] else
                    'deadline_loss' if deadline and valid else 'loss' if valid else 'unknown')
    except asyncio.CancelledError:
        interrupted_at = time.time()
        data.update(outcome='infrastructure_failure', error='Operator interrupted run',
                    failure_at=interrupted_at, operator_interrupt_at=interrupted_at,
                    shutdown_reason='operator_interrupt')
        stop.set()
        if work is not None:
            try:
                bundle, deadline, started = await work
                data.update(bundle=str(bundle), deadline_hit=deadline, search_started_at=started)
            except (OSError, RuntimeError, ValueError, ClientError, SpecError, subprocess.SubprocessError):
                pass  # Search cleanup ran before the board is stopped below.
        raise
    except (OSError, RuntimeError, ValueError, ClientError, BoardError, SpecError, subprocess.SubprocessError) as exc:
        data.update(outcome='infrastructure_failure', error=f'{type(exc).__name__}: {exc}',
                    failure_at=time.time())
        print(f"Terminal error: {data['error']}", flush=True)
    finally:
        try:
            if board:
                try:
                    export = folder / 'board/export'
                    export.mkdir()
                    await board.export(export)
                finally:
                    await board.stop()
        except (OSError, RuntimeError, ValueError, BoardError) as exc:
            error = f'Board export: {exc}'
            data.setdefault('cleanup_errors', []).append({'at': time.time(), 'error': error})
            data.setdefault('error', error)
            data['outcome'] = 'infrastructure_failure'
            print(error, flush=True)
        finally:
            phase_file = folder / 'phase.json'
            if phase_file.exists():
                data['lifecycle'] = json.loads(phase_file.read_text())
            data['duration_s'] = time.time() - data['started_at']
            save(folder / 'attempt.json', data)
    if read_current(folder / '.legion/current'):
        raise SystemExit(f'Controller still live in {folder}; stop it manually before resuming')
    print(f'{tree} {mode} n={agents}: {data["outcome"]}', flush=True)
    return data


def materialize(root, snapshot):
    """Dataset scripts resolve __file__; they cannot run out of Hub blob symlinks."""
    destination = root / 'dataset'
    marker = root / 'dataset-revision.json'
    if destination.exists():
        if not marker.exists() or json.loads(marker.read_text()) != {'revision': REV}:
            raise RuntimeError('Existing preparation dataset is unrecognized; use a fresh root')
        return destination
    with tempfile.TemporaryDirectory(prefix='.prepare-', dir=root) as temporary:
        staged = Path(temporary) / 'dataset'
        shutil.copytree(snapshot, staged, symlinks=False)
        staged.rename(destination)
    save(marker, {'revision': REV})
    return destination


def preparation_command(root, label, args, cwd=None):
    print(f'Preparing: {label} (output: {root / "prepare.log"})', flush=True)
    with (root / 'prepare.log').open('ab') as log:
        log.write(f'\nPreparing: {label}\n'.encode())
        log.flush()
        result = subprocess.run(args, cwd=cwd, stdout=log, stderr=log, check=False)
    if result.returncode:
        raise RuntimeError(f'{label} failed (exit {result.returncode}); see {root / "prepare.log"}')


def prepare(root, trees=None):
    snapshot = Path(snapshot_download(REPO, repo_type='dataset', revision=REV))
    source = materialize(root, snapshot)
    preparation_command(root, 'dataset checks (no containers)',
                        [sys.executable, str(HERE / 'check_local.py'), str(source)], cwd=source)
    for tree in [*(TREES if trees is None else trees), 'maze-t32']:
        environment = source / 'tasks' / tree / 'environment'
        preparation_command(root, f'{tree} agent and maze images',
                            ['docker', 'compose', '-f', str(environment / 'docker-compose.yaml'),
                             'build'], cwd=environment)
        preparation_command(root, f'{tree} verifier image',
                            ['docker', 'build', '-t', f'legion-maze-verifier-{tree}',
                             str(source / 'tasks' / tree / 'tests')])
    save(root / 'prepared.json', {'revision': REV, 'trees': [*(TREES if trees is None else trees), 'maze-t32']})


def qualified(root, agents):
    for path in root.glob(f'maze-t32-*-n{agents}-r*/attempt.json'):
        row = json.loads(path.read_text())
        if not smoke_ok(row):
            continue
        if agents == 4:
            board = path.parent / 'board/export/board.jsonl'
            if not board.exists():
                continue
            senders = {json.loads(line).get('message', {}).get('sender', {}).get('external_id')
                       for line in board.read_text().splitlines()}
            if len(senders - {None}) < 2:
                continue
        return True
    return False


def conditions(smoke=False, agents=1):
    if smoke:
        return [('maze-t32', 'solo' if agents == 1 else 'cooperative', agents)]
    return [(tree, mode, n) for i, tree in enumerate(TREES)
            for mode, n in CONDITIONS[i:] + CONDITIONS[:i]]


def schedule(root, cells):
    """Read-only admission/resume decisions, shared by the offline plan and launcher."""
    plan = []
    for tree, mode, n in cells:
        paths = sorted(root.glob(f'{tree}-{mode}-n{n}-r*/attempt.json'))
        rows = [json.loads(p.read_text()) for p in paths]
        action = ('blocked_live_controller' if any(
            read_current(p.parent / '.legion/current') for p in paths) else
            'blocked_unsettled_attempt' if any(r['outcome'] == 'running' for r in rows) else
            'completed' if any(finished(r) for r in rows) else
            'retry_limit' if len(rows) >= 2 else 'run')
        plan.append({'tree': tree, 'mode': mode, 'agents': n,
                     'attempt': len(rows), 'action': action})
    return plan


async def main(args):
    args.watch = args.watch or args.stream
    if args.study:
        return await study.run(args, sys.modules[__name__])
    if args.minutes is None:
        args.minutes = 180
    if args.minutes <= 0:
        raise SystemExit('--minutes must be positive')
    protocol = dict(DIAGNOSTIC if args.diagnostic else PROTOCOL)
    if args.reasoning_effort is not None:
        protocol['reasoning_effort'] = args.reasoning_effort
    root = args.root.resolve()
    cells = conditions(args.smoke, args.agents)
    allowance = (protocol['readiness_seconds'] + protocol['search_seconds'] + 180
                 if args.diagnostic else 600)
    reserve = 0 if args.diagnostic else 1800
    path = root / 'protocol.json'
    canonical = json.loads(json.dumps(protocol))
    if path.exists() and json.loads(path.read_text()) != canonical:
        raise SystemExit('Incompatible protocol; use a fresh root')
    if args.plan:
        plan = schedule(root, cells)
        qualification = {str(n): qualified(root, n) for n in (1, 4)}
        pending = sum(p['action'] == 'run' for p in plan)
        print(json.dumps({**protocol, 'execution_plan': {
            'root': str(root), 'mode': 'smoke' if args.smoke else 'matrix',
            'prepared': (root / 'prepared.json').exists(),
            'smokes_qualified': qualification, 'cells': plan, 'pending_cells': pending,
            'admission_budget_minutes': args.minutes,
            'allowance_minutes_per_cell': allowance / 60,
            'retry_reserve_minutes': reserve / 60,
            'pending_allowance_minutes': pending * allowance / 60,
            'automatic_infrastructure_retries': not args.diagnostic,
        }}, indent=2))
        return
    if args.diagnostic:
        print('Diagnostic: 32768 output tokens; 1200s request/idle timeout; '
              f"900s readiness; 1800s search; reasoning={protocol['reasoning_effort']}; "
              'no automatic retry', flush=True)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / '.driver.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another driver is using this root') from None
        path = root / 'protocol.json'
        if path.exists() and json.loads(path.read_text()) != canonical:
            raise SystemExit('Incompatible protocol; use a fresh root')
        save(path, protocol)
        if args.prepare:
            try:
                await asyncio.to_thread(prepare, root)
            except (OSError, RuntimeError, ValueError) as exc:
                raise SystemExit(f'Preparation failed: {exc}') from None
            return
        if not os.environ.get('WORKER_API_KEY'):
            raise SystemExit('Set WORKER_API_KEY for port 8001')
        if not (root / 'prepared.json').exists():
            raise SystemExit('Run --prepare first')
        if not args.smoke and not all(qualified(root, n) for n in (1, 4)):
            raise SystemExit('Complete --smoke --agents 1 and --smoke --agents 4 first')
        pending = []
        for cell in schedule(root, cells):
            if cell['action'] == 'blocked_live_controller':
                raise SystemExit('Prior controller still live; stop it before resuming')
            if cell['action'] == 'blocked_unsettled_attempt':
                raise SystemExit('Unsettled attempt: inspect its controller before resuming')
            if cell['action'] != 'run':
                continue
            pending.append((cell['tree'], cell['mode'], cell['agents'], cell['attempt']))
        print(f"{'Smoke' if args.smoke else 'Matrix'}: {len(pending)} pending of {len(cells)} cells; "
              f"{protocol['search_seconds']}s search per condition; {args.minutes:g} min admission "
              'budget (cleanup may extend beyond it)', flush=True)
        started = time.monotonic()
        retries = []
        completed = 0
        for cell in pending:
            if time.monotonic() + allowance > started + args.minutes * 60 - reserve:
                print('Admission budget exhausted; rerun the same command to resume remaining cells.',
                      flush=True)
                break
            row = await attempt(root, *cell, args.watch, protocol, args.stream, args.lines, args.scroll)
            completed += 1
            if row['outcome'] == 'infrastructure_failure' and cell[-1] == 0 and not args.diagnostic:
                retries.append((*cell[:-1], 1))
        for cell in retries:
            if time.monotonic() + allowance > started + args.minutes * 60:
                break
            await attempt(root, *cell, args.watch, protocol, args.stream, args.lines, args.scroll)
        if not args.smoke:
            print(f'Matrix invocation finished: {completed} cells attempted; '
                  f'{len(pending) - completed} deferred by the budget. '
                  f'Score saved results with: uv run --with matplotlib python {HERE / "score.py"} {root}',
                  flush=True)
        if args.smoke and not qualified(root, args.agents):
            raise SystemExit('Smoke did not qualify; inspect receipts and logs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, help='Frozen study YAML; defaults to its budget')
    parser.add_argument('--qualify-from', type=Path, help='Read-only historical smoke evidence')
    parser.add_argument('--root', type=Path, default=Path('runs/s3-maze-local'))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--plan', action='store_true')
    modes.add_argument('--prepare', action='store_true')
    modes.add_argument('--smoke', action='store_true')
    parser.add_argument('--agents', type=int, choices=(1, 4), default=1)
    parser.add_argument('--minutes', type=float,
                        help='Admission budget; use 720 for the full 30-minute matrix; resume with the same root')
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--stream', action='store_true', help='Watch recent actions in a rolling terminal view')
    parser.add_argument('--lines', type=int, choices=range(1, 101), metavar='N', default=12,
                        help='Recent actions to keep with --stream (default: 12)')
    parser.add_argument('--scroll', action='store_true', help='With --stream: print every delta')
    parser.add_argument('--reasoning-effort',
                        choices=('off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'),
                        help='Pi thinking level; diagnostic defaults to low; use a fresh root when changing it')
    parser.add_argument('--diagnostic', action='store_true',
                        help='30-minute smoke or matched matrix: 32768 output tokens; no automatic retry')
    try:
        asyncio.run(main(parser.parse_args()))
    except KeyboardInterrupt:
        print('Stopped by operator; attempt receipts and logs retained.', file=sys.stderr)
        raise SystemExit(130) from None
