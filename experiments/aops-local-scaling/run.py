"""Local SmallMath pilot. Run with uv run python experiments/aops-local-scaling/run.py."""
import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
from evidence import completed, interrupted_turns, smoke_completed
from huggingface_hub import HfApi
from huggingface_hub.errors import HfHubHTTPError, RepositoryNotFoundError, RevisionNotFoundError

from legion import results
from legion.current import read_current
from legion.harbor.builtin.resources.message_board import Resource
from legion.harbor.spec import Spec

HERE = Path(__file__).resolve().parent
PROBLEMS = [
    'smallmath-0121', 'smallmath-0154',  # level 3, first two in the pinned subset
    'smallmath-0032', 'smallmath-0036',  # level 4
    'smallmath-0037', 'smallmath-0039',  # level 5
]
SMOKE_PROBLEM = 'smallmath-0064'  # level 1: plumbing smoke, not a difficulty calibration
REVISION = '57dbf3f7e83aa8c5c980387a2216d7bb87e4e7cc'
REPO = 'HuggingFaceSwarms/SmallMath'
PROTOCOL = 4


def receipt(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def cli(folder, env, *args, timeout=90):
    with (folder / 'driver.log').open('ab') as log:
        subprocess.run([sys.executable, '-m', 'legion.cli', *args], cwd=folder,
                       env=env, stdout=log, stderr=log, check=True, timeout=timeout)


def execute(folder, env, swarm, watch=False, cell_seconds=900):
    started = time.monotonic()
    bundle = None
    forced_stop = False
    watcher = None
    watch_log = None
    try:
        cli(folder, env, 'launch', str(folder / 'spec.yaml'), '--strict')
        if watch:
            current = folder / '.legion/current'
            watch_log = (folder / 'watch.log').open('ab')
            watcher = subprocess.Popen(
                [sys.executable, '-m', 'legion.cli', 'status', swarm, '--events', '--follow'],
                cwd=folder, env=dict(env, LEGION_CURRENT=str(current), PYTHONUNBUFFERED='1'),
                stderr=watch_log,
            )
            print(f'Following all agents: {swarm}', flush=True)
        while time.monotonic() - started < cell_seconds:
            bundles = list((folder / '.legion').glob('*/run.json'))
            if bundles:
                bundle = bundles[0].parent
                break
            info = read_current(folder / '.legion/current')
            if info:
                try:
                    response = httpx.get(info['url'] + '/swarms/' + swarm,
                                         headers={'Authorization': 'Bearer ' + info['token']},
                                         timeout=3)
                    response.raise_for_status()
                    receipt(folder / 'status.json', response.json())
                except httpx.HTTPError:
                    pass  # The controller can exit between discovery and the status request.
            time.sleep(2)
        forced_stop = bundle is None
    finally:
        if watcher is not None:
            if watcher.poll() is None:
                watcher.terminate()
                try:
                    watcher.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    watcher.kill()
                    watcher.wait()
            elif watcher.returncode:
                print(f'Event watcher exited; see {folder / "watch.log"}. '
                      'The experiment continues.', flush=True)
        if watch_log is not None:
            watch_log.close()
        current = folder / '.legion/current'
        info = read_current(current)
        if bundle is None and info is not None:
            # Pin the exact controller: a stale current file must never fall back to :7860.
            stop_env = dict(env, LEGION_URL=info['url'], LEGION_TOKEN=info['token'])
            try:
                cli(folder, stop_env, 'stop', swarm, '--delete', '--yes', timeout=240)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                # Normal completion may race the explicit stop. Accept only a saved bundle
                # whose controller is no longer alive; otherwise preserve the failure.
                if read_current(current) is not None or not list((folder / '.legion').glob('*/run.json')):
                    raise
        deadline = time.monotonic() + 120
        while bundle is None and time.monotonic() < deadline:
            bundles = list((folder / '.legion').glob('*/run.json'))
            if bundles:
                bundle = bundles[0].parent
                break
            time.sleep(2)
    if bundle is None:
        raise RuntimeError('No final bundle; inspect driver.log and stop this attempt before resuming')
    result = results.load(bundle)
    interruptions = interrupted_turns(bundle)
    outcome = result.outcome.value
    reasons = list(result.reasons)
    if forced_stop:
        outcome = 'timeout'
        reasons.append('Driver watchdog expired before normal run completion')
    if interruptions:
        outcome = 'timeout' if any(i['reason'] == 'timeout' for i in interruptions) else 'harness_error'
        reasons.extend(f"{i['agent']}: turn interrupted ({i['reason']})" for i in interruptions)
    return {'bundle': str(bundle), 'outcome': outcome,
            'reasons': reasons, 'duration_s': time.monotonic() - started}


async def attempt(root, problem, workers, number, watch=False, turn_timeout=360):
    cell_seconds = 2 * turn_timeout + 180
    folder = root / f'{problem}-w{workers}-r{number}'
    folder.mkdir()
    os.chmod(folder, 0o700)
    for name in ('spec.yaml', 'operator.md', 'worker.md'):
        shutil.copyfile(HERE / name, folder / name)
    board_dir = folder / 'board'
    board_dir.mkdir()
    board = Resource({}, state_dir=board_dir, agents=[], secrets=[])
    data = {'problem': problem, 'workers': workers, 'agents': workers + 1,
            'attempt': number, 'outcome': 'running', 'revision': REVISION, 'repo': REPO,
            'protocol': PROTOCOL, 'cell_timeout_s': cell_seconds,
            'turn_timeout_s': turn_timeout, 'solve_window_s': turn_timeout}
    receipt(folder / 'attempt.json', data)
    try:
        await board.start()
        if watch:
            print(f'Board URL: {board.url}\nBoard operator token: {board.operator_token}\n'
                  f'Token file: {board_dir / "data/operator.token"}', flush=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith('LEGION_')}
        env.update(BOARD_URL=board.url, MSGBOARD_OPERATOR_TOKEN=board.operator_token,
                   RUN_NAME=f'smallmath-{problem}-w{workers}-r{number}', TASK_ID=problem,
                   WORKERS=str(workers), TURN_TIMEOUT=f'{turn_timeout}s',
                   SOLVE_WINDOW=f'{turn_timeout}s', CELL_TIMEOUT_SECONDS=str(cell_seconds))
        # Validate without resolving or downloading task data.
        previous = dict(os.environ)
        try:
            os.environ.update(env)
            Spec.load(folder / 'spec.yaml')
        finally:
            os.environ.clear()
            os.environ.update(previous)
        data.update(await asyncio.to_thread(execute, folder, env, env['RUN_NAME'], watch, cell_seconds))
    except Exception as exc:
        data.update(outcome='driver_error', reasons=[type(exc).__name__])
        raise
    finally:
        try:
            (board_dir / 'export').mkdir(exist_ok=True)
            await board.export(board_dir / 'export')
            if problem == SMOKE_PROBLEM and data['outcome'] == 'completed' and not smoke_completed(data):
                data.update(outcome='harness_error',
                            reasons=['Smoke requires answer files and posts from every agent'])
        finally:
            await board.stop()
            receipt(folder / 'attempt.json', data)
    print(f"Finished {problem}, workers={workers}: {data['outcome']}", flush=True)
    return data


def check_dataset_access():
    """Check public task availability without requiring a Hugging Face login."""
    api = HfApi(token=False)
    try:
        api.dataset_info(REPO, revision=REVISION)
    except RevisionNotFoundError:
        raise SystemExit(f'Dataset is accessible, but revision {REVISION} is unavailable. '
                         'Do not substitute main: verify the pinned experiment revision.') from None
    except RepositoryNotFoundError:
        raise SystemExit(f'Public dataset {REPO} is unavailable. Check '
                         f'https://huggingface.co/datasets/{REPO}; '
                         'this experiment does not require HF login.') from None
    except HfHubHTTPError as exc:
        raise SystemExit(f'Dataset access check failed (HTTP {exc.response.status_code}). '
                         'Check HF service availability or rate limits.') from None


async def main(args):
    if args.turn_timeout <= 0 or args.minutes <= 0:
        raise SystemExit('--turn-timeout and --minutes must be positive')
    cell_seconds = 2 * args.turn_timeout + 180
    if args.plan:
        print(json.dumps({'revision': REVISION, 'problems': PROBLEMS,
                          'worker_counts': [0, 1, 3], 'cells': 18,
                          'turn_timeout_s': args.turn_timeout, 'solve_window_s': args.turn_timeout,
                          'cell_timeout_s': cell_seconds, 'minutes': args.minutes}, indent=2))
        return
    for name in ('OPERATOR_API_KEY', 'WORKER_API_KEY', 'OPERATOR_CONTEXT_WINDOW'):
        if not os.environ.get(name):
            raise SystemExit(f'Set {name}; see README.md')
    if int(os.environ['OPERATOR_CONTEXT_WINDOW']) <= 0:
        raise SystemExit('OPERATOR_CONTEXT_WINDOW must be positive')
    # Fail before starting any services if the public dataset is unavailable.
    await asyncio.to_thread(check_dataset_access)
    await asyncio.to_thread(subprocess.run, ['docker', 'compose', 'version'], check=True)
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    end = time.monotonic() + args.minutes * 60
    if not args.smoke:
        for size in (1, 3):
            if not any(smoke_completed(json.loads(p.read_text()))
                       and json.loads(p.read_text()).get('protocol') == PROTOCOL
                       and json.loads(p.read_text()).get('turn_timeout_s') == args.turn_timeout
                       for p in root.glob(f'{SMOKE_PROBLEM}-w{size}-r*/attempt.json')):
                raise SystemExit('Complete --smoke --smoke-workers 1 and 3 before the matrix')
    cells = [(SMOKE_PROBLEM, args.smoke_workers)] if args.smoke else [
        (problem, workers) for index, problem in enumerate(PROBLEMS)
        for workers in ([0, 1, 3][index % 3:] + [0, 1, 3][:index % 3])]
    pending = []
    for problem, workers in cells:
        prior = sorted(root.glob(f'{problem}-w{workers}-r*/attempt.json'))
        records = [json.loads(p.read_text()) for p in prior]
        if any(r.get('protocol') != PROTOCOL or r.get('turn_timeout_s') != args.turn_timeout
               for r in records):
            raise SystemExit('Timing protocol changed: use a fresh --root and repeat both smokes')
        for path, record in zip(prior, records, strict=True):
            if record.get('outcome') != 'driver_error' or record.get('reasons') != ['CalledProcessError']:
                continue
            bundles = list((path.parent / '.legion').glob('*/run.json'))
            if len(bundles) != 1 or read_current(path.parent / '.legion/current') is not None:
                continue
            saved = results.load(bundles[0].parent)
            if saved.outcome.completed and not interrupted_turns(saved.root):
                record.update(outcome='completed', bundle=str(saved.root), reasons=[],
                              recovered_from='driver_error: CalledProcessError after native completion')
                receipt(path, record)
                print(f'Recovered completed result: {path.parent.name}', flush=True)
        if any(r['outcome'] == 'running' for r in records):
            raise SystemExit(f'Unfinished attempt for {problem}/w{workers}: inspect before resuming')
        if any(smoke_completed(r) if args.smoke else completed(r) for r in records) or len(records) >= 2:
            continue
        pending.append((problem, workers, len(records)))
    retries = []
    initial_end = min(end, time.monotonic() + args.minutes * 60 * 0.75)
    for problem, workers, number in pending:
        if time.monotonic() + cell_seconds > initial_end:
            break
        print(f'Running {problem}, workers={workers}, attempt={number}', flush=True)
        data = await attempt(root, problem, workers, number, args.watch, args.turn_timeout)
        if data['outcome'] != 'completed' and number == 0:
            retries.append((problem, workers, 1))
    for problem, workers, number in retries:
        if time.monotonic() + cell_seconds > end:
            break
        await attempt(root, problem, workers, number, args.watch, args.turn_timeout)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('runs/smallmath-local-scaling'))
    parser.add_argument('--minutes', type=float, default=120)
    parser.add_argument('--turn-timeout', type=int, default=360, metavar='SECONDS',
                        help='Per-turn limit for both operator and workers; also the solve window')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--watch', action='store_true',
                        help='Print the board URL/token and stream all agents for each attempt')
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--smoke-workers', type=int, choices=(1, 3), default=1)
    asyncio.run(main(parser.parse_args()))
