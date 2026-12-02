"""Frozen, sequential study scheduling. No endpoint access in planning or qualification."""
import asyncio
import fcntl
import hashlib
import json
import math
import os
import time
from pathlib import Path

import yaml
from maze_analysis import analyze, finished, timestamp


def load(path):
    definition = yaml.safe_load(path.read_text())
    if definition['budget_minutes'] <= 0 or definition['admission_seconds'] <= 0:
        raise ValueError('Study budget and admission allowance must be positive')
    if len(set(definition['trees'])) != len(definition['trees']):
        raise ValueError('Study tasks must be unique')
    if not set(definition['extension']['trees']) <= set(definition['trees']):
        raise ValueError('Extension must use primary tasks')
    return definition


def cells(definition):
    primary = definition['conditions']
    result = [(t, m, n) for i, t in enumerate(definition['trees'])
              for m, n in primary[i % len(primary):] + primary[:i % len(primary)]]
    extension = definition['extension']['conditions']
    result += [(t, m, n) for i, t in enumerate(definition['extension']['trees'])
               for m, n in (extension if i % 2 == 0 else list(reversed(extension)))]
    return result


def receipts(root):
    return [(p, json.loads(p.read_text())) for p in sorted(root.glob('*/attempt.json'))]


def decisions(root, definition, driver):
    existing = receipts(root)
    blocked = any(driver.read_current(p.parent / '.legion/current') for p, _ in existing)
    # Include controller discovery files whose receipt was never written.
    blocked |= any(driver.read_current(p) for p in root.glob('*/.legion/current'))
    unsettled = any(r.get('outcome') == 'running' for _, r in existing)
    plan = []
    primary_count = len(definition['trees']) * len(definition['conditions'])
    for i, (tree, mode, n) in enumerate(cells(definition)):
        rows = [r for _, r in existing if (r['tree'], r['mode'], r['agents']) == (tree, mode, n)]
        action = ('blocked_live_controller' if blocked else 'blocked_unsettled_attempt' if unsettled
                  else 'attempted' if rows else 'run')
        plan.append({'tree': tree, 'mode': mode, 'agents': n, 'attempt': 0, 'action': action,
                     'stage': 'primary' if i < primary_count else 'extension'})
    return plan


def qualification(source, definition, driver):
    if source is None:
        return {'ok': False, 'reason': 'Pass --qualify-from with the existing smoke root'}
    path = source / 'protocol.json'
    if not path.exists():
        return {'ok': False, 'reason': 'Missing source protocol', 'source': str(source)}
    old = json.loads(path.read_text())
    expected = definition['protocol']
    # The legacy protocol did not serialize context; verify it from each qualifying spec below.
    keys = set(expected) - {'context_window'}
    mismatches = [k for k in sorted(keys) if old.get(k) != expected[k]]
    evidence = {}
    for n in (1, 4):
        evidence[str(n)] = []
        for p, row in receipts(source):
            if row['tree'] != 'maze-t32' or row['agents'] != n or not driver.smoke_ok(row):
                continue
            if row.get('operator_interrupt_at'):
                continue
            spec = driver.Spec.load(p.parent / 'spec.yaml').model_dump(mode='json')
            actual = spec['inference']
            expected_spec, expected_team = driver.configuration('maze-t32', n, n == 4, protocol=expected)
            phase_settings = row.get('lifecycle', {}).get('settings', {})
            matches = ((p.parent / 'team.md').read_text() == expected_team and
                       all(phase_settings.get(k) == expected[k] for k in keys) and
                       all(spec[k] == expected_spec[k] for k in ('limits', 'loop', 'environment', 'success_check')) and
                       spec['workers']['turn_timeout'] == expected_spec['workers']['turn_timeout'] and
                       spec['task']['revision'] == expected['revision'] and
                       spec['model'] == expected['model'] and
                       actual['urls'] == [expected['endpoint']] and
                       all(actual.get(k) == expected[k] for k in
                           ('context_window', 'max_output_tokens', 'request_timeout_seconds',
                            'reasoning_effort')))
            if not matches:
                continue
            if n == 4:
                board = p.parent / 'board/export/board.jsonl'
                if not board.exists():
                    continue
                senders = {json.loads(line).get('message', {}).get('sender', {}).get('external_id')
                           for line in board.read_text().splitlines()}
                if len(senders - {None}) < 2:
                    continue
            evidence[str(n)].append(str(p.resolve()))
    return {'ok': not mismatches and all(evidence.values()), 'source': str(source.resolve()),
            'mismatched_settings': mismatches, 'smoke_receipts': evidence}


def capacity(row):
    """Require affirmative per-agent evidence, never treat an eight-agent label as capacity."""
    if not finished(row) or not row.get('bundle') or row.get('error') or row.get('operator_interrupt_at'):
        return {'ok': False, 'reason': 'Engineering attempt failed or has no bundle'}
    folder = Path(row['bundle'])
    event_path = folder / 'events.jsonl'
    events = [json.loads(line) for line in event_path.read_text().splitlines()] if event_path.exists() else []
    # Only search-turn events count, so setup activity cannot qualify a stalled search.
    started = row.get('search_started_at', float('inf'))
    native = analyze(row['bundle'], row.get('search_started_at'), row.get('search_seconds', 300),
                     row.get('lifecycle'))
    if len(native['agents']) != 8 or not all(a['evidence'] for a in native['agents']) or native['provider_errors']:
        return {'ok': False, 'reason': 'Missing Trial evidence or provider failure'}
    activity, board_reads = {}, set()
    for e in events:
        message = e.get('data', {}).get('message', {})
        at = message.get('timestamp')
        at = at / 1000 if isinstance(at, (int, float)) else timestamp(e['ts'])
        if at < started:
            continue
        name = e.get('agent')
        if not name:
            continue
        a = activity.setdefault(name, {'model': False, 'tool': False, 'board_read': False, 'board': False})
        if message.get('role') == 'assistant':
            a['model'] = True
            for part in message.get('content', []):
                if part.get('type') == 'toolCall' and ('message_board.read' in json.dumps(part.get('arguments', {}))
                                                       or part.get('name') == 'message_board.read'):
                    board_reads.add((name, part.get('id')))
        if message.get('role') == 'toolResult' and not message.get('isError'):
            a['tool'] = True
            if (name, message.get('toolCallId')) in board_reads:
                for part in message.get('content', []):
                    try:
                        response = json.loads(part.get('text', ''))
                    except (ValueError, TypeError):
                        continue
                    if isinstance(response, dict) and isinstance(response.get('messages'), list):
                        a['board_read'] = True
    board = Path(row['receipt_folder']) / 'board/export/board.jsonl'
    if board.exists():
        for line in board.read_text().splitlines():
            name = json.loads(line).get('message', {}).get('sender', {}).get('external_id')
            if name in activity:
                activity[name]['board'] = True
    admission = row.get('lifecycle', {}).get('prompt_admission', {})
    # The bulk API exposes matched/queued/pending/skipped; persist the whole receipt for audit.
    ok = (len(activity) == 8 and set(activity) == {a['agent'] for a in native['agents']}
          and not native['early_moves'] and all(all(a.values()) for a in activity.values())
          and admission.get('matched') == admission.get('queued') == 8 and admission.get('pending') == 0)
    return {'ok': ok, 'agents': activity, 'prompt_admission': admission,
            'observed_peak_working': row.get('lifecycle', {}).get('observed_peak_working', 0),
            'interpretation': 'Working/admitted turns are not simultaneous GPU executions.'}


def prepared(root, definition):
    path = root / 'prepared.json'
    if not path.exists():
        return False
    record = json.loads(path.read_text())
    return (record.get('revision') == definition['protocol']['revision'] and
            {*definition['trees'], definition['engineering']['tree']} <= set(record.get('trees', [])))


def preview(root, definition, state, driver):
    plan = decisions(root, definition, driver)
    remaining = max(0, state['budget_minutes'] * 60 - state['active_seconds'])
    available = remaining
    check = state.get('engineering', {}).get('status', 'pending')
    for cell in plan:
        if cell['action'] != 'run':
            continue
        if cell['stage'] == 'extension' and check != 'passed':
            cell['action'] = 'skipped_capacity_check' if check == 'failed' else 'deferred_capacity_check'
        elif available < definition['admission_seconds']:
            cell['action'] = 'deferred_budget'
        else:
            available -= definition['admission_seconds']
    return {'remaining_minutes': remaining / 60, 'active_seconds': state['active_seconds'],
            'allowance_minutes_per_cell': definition['admission_seconds'] / 60,
            'prepared': prepared(root, definition),
            'preparation_tasks': [*definition['trees'], definition['engineering']['tree']],
            'engineering': state.get('engineering', {'status': 'pending'}),
            'engineering_minimum_remaining_minutes': definition['engineering']['minimum_remaining_seconds'] / 60,
            'projection': 'Conservative 48-minute allowances; actual early finishes can admit later cells.',
            'cells': plan}


async def run(args, driver):
    definition = load(args.study)
    if args.diagnostic or args.smoke or args.reasoning_effort is not None:
        raise SystemExit('--study freezes protocol; do not combine with diagnostic/smoke/reasoning overrides')
    minutes = definition['budget_minutes'] if args.minutes is None else args.minutes
    if not math.isfinite(minutes) or minutes <= 0:
        raise SystemExit('--minutes must be finite and positive')
    root = args.root.resolve()
    # Freeze local prompt/config inputs as well as the declarative schedule.
    inputs = {name: hashlib.sha256((driver.HERE / name).read_bytes()).hexdigest()
              for name in ('local.yaml', 'local-team.md', 'local-cooperation.md')}
    manifest = {'definition': definition, 'inputs': inputs, 'search_prompt': driver.SEARCH}
    manifest_path = root / 'study.json'
    state_path = root / 'study-state.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
        raise SystemExit('Frozen study or prompt settings changed; use a fresh root')
    if manifest_path.exists() and not state_path.exists():
        raise SystemExit('Missing cumulative study state; restore it before resuming')
    if not manifest_path.exists() and (root / 'protocol.json').exists():
        raise SystemExit('Study needs a fresh root; do not mix with the pilot')
    state = json.loads(state_path.read_text()) if state_path.exists() else {
        'budget_minutes': minutes, 'active_seconds': 0, 'engineering': {'status': 'pending'}}
    if not math.isfinite(state['active_seconds']) or state['active_seconds'] < 0:
        raise SystemExit('Invalid cumulative study state')
    if state['budget_minutes'] != minutes:
        raise SystemExit('Resume with the same cumulative --minutes budget')
    qual = qualification(args.qualify_from, definition, driver)
    if args.plan:
        print(json.dumps({'study': manifest, 'qualification': qual,
                          'execution_plan': preview(root, definition, state, driver)}, indent=2))
        return
    if not qual['ok']:
        raise SystemExit(f'Smoke qualification failed: {json.dumps(qual)}')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / '.driver.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another driver is using this root') from None
        # Re-read after taking the lock: another invocation may have just completed.
        if state_path.exists():
            state = json.loads(state_path.read_text())
        if state['budget_minutes'] != minutes:
            raise SystemExit('Resume with the same cumulative --minutes budget')
        if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
            raise SystemExit('Frozen study changed while waiting for the driver lock')
        plan = decisions(root, definition, driver)
        if any(c['action'].startswith('blocked') for c in plan):
            raise SystemExit('Earlier controller or unsettled attempt blocks resume; inspect and stop it manually')
        driver.save(manifest_path, manifest)
        driver.save(state_path, state)
        protocol = {**definition['protocol'], 'study': definition['name'],
                    'trees': definition['trees'], 'conditions': definition['conditions']}
        driver.save(root / 'protocol.json', protocol)
        if args.prepare:
            await asyncio.to_thread(driver.prepare, root, definition['trees'])
            return
        if not prepared(root, definition):
            raise SystemExit('Run --prepare for all study tasks first')
        if not os.environ.get('WORKER_API_KEY'):
            raise SystemExit('Set WORKER_API_KEY for port 8001')
        state['qualification'] = qual
        baseline, start = state['active_seconds'], time.monotonic()

        def checkpoint():
            state['active_seconds'] = baseline + time.monotonic() - start
            driver.save(state_path, state)

        async def ticker():
            while True:
                checkpoint()
                await asyncio.sleep(1)

        timer = asyncio.create_task(ticker())
        try:
            for cell in plan:
                if cell['action'] != 'run':
                    continue
                checkpoint()
                remaining = minutes * 60 - state['active_seconds']
                if cell['stage'] == 'extension':
                    engineering = state['engineering']
                    if engineering['status'] == 'pending':
                        checks = [(p, r) for p, r in receipts(root) if r['tree'] == definition['engineering']['tree']]
                        if not checks and remaining < definition['engineering']['minimum_remaining_seconds']:
                            print('Extension deferred: engineering check needs at least two hours remaining.')
                            break
                        config = {**protocol, 'engineering': True,
                                  'search_seconds': definition['engineering']['search_seconds'],
                                  'engineering_allowance_seconds': definition['engineering']['allowance_seconds']}
                        # A previous check receipt is consumed even after a driver crash; never retry it.
                        if checks:
                            p, row = checks[0]
                        else:
                            row = await driver.attempt(root, definition['engineering']['tree'],
                                                       'cooperative', 8, 0, args.watch, config,
                                                       args.stream, args.lines, args.scroll)
                            p = root / f"{definition['engineering']['tree']}-cooperative-n8-r0/attempt.json"
                        row['receipt_folder'] = str(p.parent)
                        try:
                            evidence = capacity(row)
                        except (OSError, ValueError, KeyError) as exc:
                            evidence = {'ok': False, 'reason': f'Unreadable capacity evidence: {exc}'}
                        state['engineering'] = {'status': 'passed' if evidence['ok'] else 'failed',
                                                'evidence': evidence}
                        checkpoint()
                    if state['engineering']['status'] != 'passed':
                        print('Eight-agent measurements explicitly skipped: capacity check failed.')
                        break
                checkpoint()
                if minutes * 60 - state['active_seconds'] < definition['admission_seconds']:
                    print('Cumulative admission budget exhausted; remaining conditions deferred.')
                    break
                await driver.attempt(root, cell['tree'], cell['mode'], cell['agents'], 0,
                                     args.watch, protocol, args.stream, args.lines, args.scroll)
                checkpoint()
        finally:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
            checkpoint()
        print(f'Study paused/finished; {state["active_seconds"] / 60:.1f} active minutes used. '
              f'Score with: uv run --with matplotlib python {driver.HERE / "score.py"} {root}')
