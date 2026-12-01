"""Read maze service evidence; never infer a win from a model's assertion."""
import json
from datetime import datetime

from legion import results


def timestamp(value):
    return float(value) if isinstance(value, (int, float)) else datetime.fromisoformat(value).timestamp()


def analyze(bundle, search_started=None, search_seconds=360):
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
    last_assistant = {}
    events = run.root / 'events.jsonl'
    if events.exists():
        for line in events.read_text().splitlines():
            event = json.loads(line)
            message = event.get('data', {}).get('message', {})
            if message.get('role') == 'assistant':
                last_assistant[event.get('agent')] = message.get('stopReason')
    errors = [agent for agent, reason in last_assistant.items() if reason == 'error']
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
    return {'native_outcome': run.outcome.value, 'winners': winners,
            'late_winners': late, 'early_moves': early, 'provider_errors': errors, 'agents': agents}


def finished(receipt):
    return receipt.get('outcome') in ('win', 'loss', 'deadline_loss')


def smoke_ok(receipt):
    if not finished(receipt) or not receipt.get('bundle'):
        return False
    evidence = analyze(receipt['bundle'], receipt.get('search_started_at'), receipt.get('search_seconds', 360))
    # Early verified wins may deliberately stop peers before they explore.
    if evidence['winners']:
        return True
    return all(a['evidence'] and a.get('moves') for a in evidence['agents'])
