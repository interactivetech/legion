"""Read maze service evidence; never infer a win from a model's assertion."""
import json
import re
from datetime import datetime

from legion import results


def timestamp(value):
    return float(value) if isinstance(value, (int, float)) else datetime.fromisoformat(value).timestamp()


def analyze(bundle, search_started=None, search_seconds=360, lifecycle=None):
    run = results.load(bundle)
    agents = []
    for agent in run.agents:
        if not agent.trials:
            agents.append({'agent': agent.name, 'evidence': False})
            continue
        trial = agent.trials[-1]
        directory = run.root / trial.verifier_dir if trial.verifier_dir else None
        final = directory / 'final.json' if directory else None
        moves = directory / 'moves.jsonl' if directory else None
        if not final or not final.exists() or not moves.exists():
            agents.append({'agent': agent.name, 'evidence': False})
            continue
        state = json.loads(final.read_text())
        walk = [json.loads(line) for line in moves.read_text().splitlines()]
        # Preserve native records for auditing; traversal metrics derive from observed moves.
        agents.append({'agent': agent.name, 'evidence': True, 'reward': agent.reward,
                       'final': state, 'moves': walk})
    failures = []
    lifecycle = lifecycle or {}
    events = run.root / 'events.jsonl'
    if events.exists():
        entries = [json.loads(line) for line in events.read_text().splitlines()]
        terminations = {(e.get('agent'), e.get('turn_id')): e['data'].get('data', {})
                        for e in entries if e.get('type') == 'turn_ended'}
        last_assistant = {(e.get('agent'), e.get('turn_id')): e for e in entries
                          if e.get('data', {}).get('message', {}).get('role') == 'assistant'}
        for event in entries:
            message = event.get('data', {}).get('message', {})
            if message.get('role') != 'assistant' or not (
                    message.get('stopReason') == 'error' or message.get('errorMessage')):
                continue
            value = message.get('timestamp')
            # Pi timestamps the message's creation, not its failure. Keep that distinction.
            message_at = value / 1000 if isinstance(value, (int, float)) else None
            termination = terminations.get((event.get('agent'), event.get('turn_id')), {})
            at = termination.get('observed_end_at')
            error = str(message.get('errorMessage') or '')
            cancellation = any(word in error.lower() for word in ('terminated', 'abort', 'cancel'))
            stop_at = lifecycle.get('stop_requested_at')
            expected = (cancellation and at is not None and stop_at is not None and at >= stop_at
                        and termination.get('status') == 'interrupted'
                        and last_assistant.get((event.get('agent'), event.get('turn_id'))) is event)
            classification = ('shutdown_cancellation' if expected else
                              'ambiguous_cancellation' if cancellation else
                              'provider_error' if re.search(r'\b[45]\d\d\b|api|provider|connection|timeout',
                                                           error, re.IGNORECASE) else 'unknown')
            failures.append({'agent': event.get('agent'), 'observed_end_at': at,
                             'message_at': message_at, 'error': error,
                             'stop_reason': message.get('stopReason'),
                             'event_at': event.get('ts'), 'classification': classification})
    errors = sorted({failure['agent'] for failure in failures
                     if failure['classification'] == 'provider_error'})
    winners, late, early = [], [], False
    for agent in agents:
        if not agent['evidence']:
            continue
        if search_started:
            early |= any(timestamp(m['time']) < search_started for m in agent['moves'])
        if agent.get('reward') == 1:
            reached = agent['final'].get('reached_at')
            if reached and (search_started is None or timestamp(reached) <= search_started + search_seconds):
                winners.append(agent['agent'])
            else:
                late.append(agent['agent'])
    reliability = ('provider_errors' if errors else
                   'ambiguous_errors' if any(f['classification'] != 'shutdown_cancellation'
                                             for f in failures) else
                   'shutdown_cancellations_only' if failures else 'no_errors_observed')
    return {'native_outcome': run.outcome.value, 'winners': winners,
            'late_winners': late, 'early_moves': early, 'provider_errors': errors,
            'execution_reliability': reliability,
            'failures': failures, 'lifecycle': lifecycle, 'agents': agents}


def finished(receipt):
    return receipt.get('outcome') in ('win', 'loss', 'deadline_loss')


def smoke_ok(receipt):
    if not finished(receipt) or not receipt.get('bundle'):
        return False
    evidence = analyze(receipt['bundle'], receipt.get('search_started_at'),
                       receipt.get('search_seconds', 360), receipt.get('lifecycle'))
    # Early verified wins may deliberately stop peers before they explore.
    if evidence['winners']:
        return True
    return all(a['evidence'] and a.get('moves') for a in evidence['agents'])
