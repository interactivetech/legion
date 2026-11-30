"""Additional experiment evidence beyond a Harbor verifier's numeric reward."""
import json
from pathlib import Path

from legion import results


def interrupted_turns(bundle):
    """Controller turn timeouts can leave a normal Trial result and reward zero."""
    path = Path(bundle) / 'events.jsonl'
    if not path.exists():
        return []
    interrupted = []
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event.get('type') == 'turn_interrupted':
            data = event.get('data', {})
            reason = data.get('data', data).get('reason', 'unknown')
            interrupted.append({'agent': event.get('agent'), 'reason': reason})
    return interrupted


def completed(record):
    """Apply evidence checks to old receipts too, without rewriting their history."""
    return (record.get('outcome') == 'completed' and record.get('bundle')
            and not interrupted_turns(record['bundle']))


def smoke_completed(record):
    """A plumbing smoke needs submitted files and actual board communication."""
    if not completed(record):
        return False
    run = results.load(record['bundle'])
    for agent in run.agents:
        if not agent.trials:
            return False
        answer = run.root / agent.trials[-1].result_path.parent / 'artifacts/app/answer.txt'
        if not answer.is_file() or not answer.read_text().strip():
            return False
    board = run.root.parent.parent / 'board/export/board.jsonl'
    if not board.exists():
        return False
    senders = set()
    for line in board.read_text().splitlines():
        message = json.loads(line)
        sender = message.get('message', message).get('sender', {})
        senders.add(sender.get('external_id'))
    return all(agent.name in senders for agent in run.agents)
