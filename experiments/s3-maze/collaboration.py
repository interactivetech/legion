"""Offline board exposure and maze behavior audit; associations do not establish adoption."""
import argparse
import csv
import hashlib
import json
import re
import shlex
from collections import Counter, defaultdict
from pathlib import Path

from maze_analysis import analyze, timestamp

ROOM = re.compile(r'\bR\d+\b')


def text_content(message):
    content = message.get('content', [])
    return content if isinstance(content, str) else '\n'.join(
        part.get('text', '') for part in content if isinstance(part, dict))


def json_values(text):
    """Recover complete JSON values from shell output, ignoring truncated/invalid values."""
    decoder = json.JSONDecoder()
    offset = 0
    while match := re.search(r'[\[{]', text[offset:]):
        offset += match.start()
        try:
            value, end = decoder.raw_decode(text, offset)
        except ValueError:
            offset += 1
            continue
        yield value
        offset = end


def event_time(message):
    value = message.get('timestamp')
    if isinstance(value, (int, float)):
        return value / 1000
    return timestamp(value) if value else None


def messages(bundle):
    seen, output = set(), []
    for line in (bundle / 'events.jsonl').read_text().splitlines():
        event = json.loads(line)
        data = event.get('data', {})
        message = data.get('message', {})
        if not message:
            continue
        key = (event.get('agent'), data.get('id') or hashlib.sha256(line.encode()).hexdigest())
        if key in seen:
            continue
        seen.add(key)
        output.append((event.get('agent'), message, data.get('id')))
    return output


def direct_board_call(part):
    if part.get('name') != 'bash':
        return None
    try:
        args = shlex.split(part.get('arguments', {}).get('command', ''))
    except ValueError:
        return None
    if (len(args) in (2, 4) and args[0] == 'legion-tool' and args[1] in
            ('message_board.read', 'message_board.post')):
        if len(args) == 4:
            if args[2] != '--json':
                return None
            try:
                if not isinstance(json.loads(args[3]), dict):
                    return None
            except ValueError:
                return None
        return args[1].split('.')[-1]
    return None


def concentration(counts, expected):
    total = sum(counts.values())
    hhi = sum((v / total) ** 2 for v in counts.values()) if total else None
    return {'contributors': len(counts), 'expected_agents': expected, 'total': total,
            'max_share': max(counts.values()) / total if total else None,
            'hhi': hhi,
            'normalized_hhi': (hhi - 1 / expected) / (1 - 1 / expected) if hhi is not None and expected > 1 else None,
            'by_agent': dict(sorted(counts.items()))}


def write_csv(path, rows, fields):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v
                             for k, v in row.items() if k in fields})


def audit(folder, receipt):
    bundle = Path(receipt['bundle'])
    events = messages(bundle)
    start = receipt['search_started_at']
    end = min(start + receipt['search_seconds'],
              receipt.get('lifecycle', {}).get('stop_requested_at', float('inf')))
    evidence = analyze(bundle, start, receipt['search_seconds'], receipt.get('lifecycle'))
    moves, initial = {}, {}
    for agent in evidence['agents']:
        if not agent['evidence']:
            continue
        initial[agent['agent']] = agent['final']['start']
        moves[agent['agent']] = sorted(
            [(timestamp(m['time']), m['from'], m['to']) for m in agent['moves']
             if m.get('ok') and start <= timestamp(m['time']) <= end])
    visited = {a: {to for _, _, to in walk} - {initial[a]} for a, walk in moves.items()}
    edge_sets = {a: {tuple(sorted((fr, to))) for _, fr, to in walk} for a, walk in moves.items()}
    unique = set().union(*visited.values()) if visited else set()
    sum_unique = sum(map(len, visited.values()))
    all_edges = set().union(*edge_sets.values()) if edge_sets else set()
    sum_edges = sum(map(len, edge_sets.values()))
    board = folder / 'board/export/board.jsonl'
    posts = {r['message']['id']: r['message'] for r in
             (json.loads(line) for line in board.read_text().splitlines())} if board.exists() else {}
    search_posts = {k: p for k, p in posts.items() if start <= p['created_at'] <= end}
    calls, exposures, pages = {}, {}, []
    assistant = defaultdict(list)
    tokens = Counter()
    for agent, message, mid in events:
        at = event_time(message)
        if message.get('role') == 'assistant':
            if at is not None and start <= at <= end:
                # Include tool arguments and explicit assistant text, exclude private thinking.
                content = message.get('content', [])
                visible = '\n'.join(p.get('text', '') if p.get('type') == 'text' else
                                    json.dumps(p.get('arguments', {})) if p.get('type') == 'toolCall'
                                    else '' for p in content if isinstance(p, dict))
                assistant[agent].append((at, visible, mid))
            for name in ('input', 'output', 'cacheRead'):
                tokens[name] += message.get('usage', {}).get(name, 0) or 0
            for part in message.get('content', []):
                if isinstance(part, dict) and part.get('type') == 'toolCall':
                    calls[agent, part.get('id')] = direct_board_call(part)
    direct_durations = Counter()
    direct_results = Counter()
    for agent, message, mid in events:
        at = event_time(message)
        if message.get('role') != 'toolResult' or at is None or not start <= at <= end:
            continue
        kind = calls.get((agent, message.get('toolCallId')))
        if kind:
            direct_results[kind] += 1
            direct_durations[kind] += message.get('durationMs', 0) or 0
        if message.get('isError'):
            continue
        body = text_content(message)
        for value in json_values(body):
            if not isinstance(value, dict) or not isinstance(value.get('messages'), list):
                continue
            entries = value['messages']
            ids = []
            for entry in entries:
                if isinstance(entry, dict):
                    pid = entry.get('id')
                    if pid in posts and entry.get('body') == posts[pid]['body']:
                        ids.append(pid)
                elif isinstance(entry, str) and (match := re.match(r'^#(\d+)\s', entry)):
                    pid = int(match[1])
                    if pid in posts and posts[pid]['body'] in entry:
                        ids.append(pid)
            if entries and len(ids) != len(entries):
                continue
            if not entries and kind != 'read':
                continue
            pages.append({'agent': agent, 'at': at, 'post_ids': ids,
                          'bytes': len(json.dumps(value, ensure_ascii=False).encode()),
                          'source_message': mid})
            for pid in ids:
                if pid not in search_posts:
                    continue
                key = (pid, agent)
                # Do not infer request timing from controller event receipt time (often batched).
                exposures[key] = min(at, exposures.get(key, float('inf')))
    post_rows, followups = [], []
    for pid, post in search_posts.items():
        author = post['sender']['external_id']
        peer_exposures = {a: at for (p, a), at in exposures.items() if p == pid and a != author}
        rooms = set(ROOM.findall(post['body']))
        for agent, at in peer_exposures.items():
            known = {initial.get(agent)} | {r for tm, fr, to in moves.get(agent, []) if tm < at for r in (fr, to)}
            unseen = rooms - known
            later = [(tm, to) for tm, _, to in moves.get(agent, []) if tm > at and to in unseen]
            # Lexical reference candidates require a posted room in a later assistant action/text.
            # This does not establish that the reference or move was caused by the post.
            refs = [(tm, mid, sorted(rooms & set(ROOM.findall(txt))))
                    for tm, txt, mid in assistant.get(agent, []) if tm > at and rooms & set(ROOM.findall(txt))]
            if later or refs:
                followups.append({'post_id': pid, 'author': author, 'recipient': agent,
                                  'exposure_at': at, 'post_body': post['body'],
                                  'previously_unseen_posted_rooms': sorted(unseen),
                                  'first_later_move_at': later[0][0] if later else None,
                                  'first_later_move_to': later[0][1] if later else None,
                                  'first_reference_at': refs[0][0] if refs else None,
                                  'reference_event_id': refs[0][1] if refs else None,
                                  'referenced_rooms': refs[0][2] if refs else [],
                                  'team_verified_win': bool(evidence['winners']),
                                  'recipient_verified_exit': agent in evidence['winners']})
        # Exact copies only; semantic replication and synthesis require a separate annotation.
        same_text = [p for p in search_posts.values() if p['id'] != pid and p['created_at'] < post['created_at']
                     and p['sender']['external_id'] != author and p['body'].strip() == post['body'].strip()
                     and (p['id'], author) in exposures and exposures[p['id'], author] < post['created_at']]
        post_rows.append({'post_id': pid, 'author': author, 'created_at': post['created_at'],
                          'body': post['body'], 'room_mentions': sorted(rooms),
                          'observed_peer_readers': sorted(peer_exposures),
                          'peer_readers_count': len(peer_exposures),
                          'possible_peer_readers': receipt['agents'] - 1,
                          'first_peer_exposure_at': min(peer_exposures.values()) if peer_exposures else None,
                          'self_exposure_observed': (pid, author) in exposures,
                          'exact_copy_of_exposed_peer_post_ids': [p['id'] for p in same_text]})
    author_counts = Counter(p['sender']['external_id'] for p in search_posts.values())
    delivered_credit = Counter()
    for p in post_rows:
        delivered_credit[p['author']] += p['peer_readers_count']
    summary = {'tree': receipt['tree'], 'mode': receipt['mode'], 'agents': receipt['agents'],
               'outcome': receipt['outcome'], 'search_seconds': receipt['search_seconds'],
               'observed_search_seconds': end - start,
               'agents_making_moves': sum(bool(walk) for walk in moves.values()),
               'first_branch_by_agent': {a: walk[0][2] for a, walk in moves.items() if walk},
               'distinct_first_branches': len({walk[0][2] for walk in moves.values() if walk}),
               'search_posts': len(search_posts), 'all_exported_posts': len(posts),
               'post_authors': concentration(author_counts, receipt['agents']),
               'peer_delivery_credit': concentration(Counter({a: n for a, n in delivered_credit.items() if n}), receipt['agents']),
               'model_visible_pages': len(pages), 'empty_direct_read_pages': sum(not p['post_ids'] for p in pages),
               'agents_with_visible_pages': len({p['agent'] for p in pages}),
               'agents_observed_receiving_peer_posts': len({a for (pid, a) in exposures if a != posts[pid]['sender']['external_id']}),
               'posts_with_observed_peer_reader': sum(bool(p['peer_readers_count']) for p in post_rows),
               'observed_unique_peer_post_deliveries': sum(p['peer_readers_count'] for p in post_rows),
               'possible_unique_peer_post_deliveries': len(search_posts) * (receipt['agents'] - 1),
               'peer_post_pairs_with_later_reference': sum(bool(f['reference_event_id']) for f in followups),
               'peer_post_pairs_with_later_unseen_room_visit': sum(f['first_later_move_at'] is not None for f in followups),
               'exact_copy_posts_after_peer_exposure': sum(bool(p['exact_copy_of_exposed_peer_post_ids']) for p in post_rows),
               'unique_team_rooms': len(unique), 'sum_agent_unique_rooms': sum_unique,
               'duplicate_room_entries_across_agent_sets': sum_unique - len(unique),
               'duplicate_room_fraction': (sum_unique - len(unique)) / sum_unique if sum_unique else None,
               'unique_team_edges': len(all_edges), 'sum_agent_unique_edges': sum_edges,
               'duplicate_edge_fraction': (sum_edges - len(all_edges)) / sum_edges if sum_edges else None,
               'successful_moves': sum(map(len, moves.values())),
               'model_visible_board_page_bytes': sum(p['bytes'] for p in pages),
               'posted_utf8_bytes': sum(len(p['body'].encode()) for p in search_posts.values()),
               'direct_board_tool_results': dict(direct_results),
               'direct_board_tool_duration_ms_sum': dict(direct_durations),
               'all_phase_recorded_tokens': dict(tokens)}
    return summary, post_rows, followups, pages


def plot_report(report, output):
    # Optional plotting dependency; the audit itself needs no plotting package.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    cooperative = [r for r in report['runs'] if r['mode'] == 'cooperative']
    fig, (ax, overlap) = plt.subplots(2, 1, figsize=(10, 8))
    positions = list(range(len(cooperative)))
    ax.bar(positions, [r['search_posts'] for r in cooperative], label='Posts before cutoff', color='#c9d9ed')
    ax.bar(positions, [r['posts_with_observed_peer_reader'] for r in cooperative],
           label='Posts observed in a peer tool result (lower bound)', color='#326a9b')
    ax.set(xticks=positions, xticklabels=[r['tree'].replace('maze-', '') + f" / {r['agents']}" for r in cooperative],
           ylabel='Posts', title='Captured board exposure by maze / team size')
    ax.tick_params(axis='x', rotation=45)
    ax.legend(fontsize=8)
    values, labels = [], []
    for n in (2, 4):
        for mode in ('independent', 'cooperative'):
            runs = [r for r in report['runs'] if r['mode'] == mode and r['agents'] == n]
            denominator = sum(r['sum_agent_unique_rooms'] for r in runs)
            numerator = sum(r['duplicate_room_entries_across_agent_sets'] for r in runs)
            values.append(100 * numerator / denominator if denominator else 0)
            labels.append(f'{mode} {n}')
    bars = overlap.bar(labels, values, color=['#888888', '#326a9b'] * 2)
    for bar, value in zip(bars, values):
        overlap.text(bar.get_x() + bar.get_width() / 2, value + 1, f'{value:.1f}%', ha='center')
    overlap.set(ylabel='Cross-agent room overlap (%)', ylim=(0, max(values) + 9),
                title='Pooled overlap across six mazes per condition; descriptive')
    for axis in (ax, overlap):
        axis.grid(axis='y', alpha=.2)
        axis.set_axisbelow(True)
    fig.suptitle('s3-maze: observed communication and exploration overlap')
    fig.tight_layout(rect=(0, .03, 1, .96))
    fig.text(.5, .015, 'Hidden script reads are missing; shared corridors and early stopping affect overlap.',
             ha='center', fontsize=9)
    for ext in ('png', 'svg'):
        path = output / f'utilization.{ext}'
        fig.savefig(path, dpi=180)
        if ext == 'svg':
            path.write_text('\n'.join(line.rstrip() for line in path.read_text().splitlines()) + '\n')
    plt.close(fig)


def main(root, output, figures=False):
    output.mkdir(parents=True, exist_ok=True)
    runs, posts, followups, pages = [], [], [], []
    for path in sorted(root.glob('*/attempt.json')):
        receipt = json.loads(path.read_text())
        if receipt['tree'] == 'maze-t32' or not receipt.get('bundle'):
            continue
        run, pp, ff, vv = audit(path.parent, receipt)
        runs.append(run)
        for source, target in ((pp, posts), (ff, followups), (vv, pages)):
            target.extend({'tree': run['tree'], 'mode': run['mode'], 'agents': run['agents'], **row} for row in source)
    cooperative = [r for r in runs if r['mode'] == 'cooperative']
    total = {k: sum(r[k] for r in cooperative) for k in (
        'search_posts', 'all_exported_posts', 'model_visible_pages', 'empty_direct_read_pages',
        'agents_observed_receiving_peer_posts', 'posts_with_observed_peer_reader',
        'observed_unique_peer_post_deliveries', 'possible_unique_peer_post_deliveries',
        'peer_post_pairs_with_later_reference', 'peer_post_pairs_with_later_unseen_room_visit',
        'exact_copy_posts_after_peer_exposure', 'model_visible_board_page_bytes', 'posted_utf8_bytes')}
    report = {'source_root_name': root.name, 'cooperative_runs': len(cooperative),
              'cooperative_agent_slots': sum(r['agents'] for r in cooperative),
              'totals': total, 'runs': runs,
              'source_hashes': {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in sorted(root.glob('*/board/export/board.jsonl'))},
              'definitions': {
                  'window': 'Search start through the earlier of recorded stop request and the 30-minute deadline. All-phase board/tokens are labeled separately.',
                  'readership': 'Lower bound: a known post is present in a captured tool-result board page. Not comprehension; hidden script polls can be missing.',
                  'time': 'Pi message timestamps for tool-result exposure, native move timestamps for action. Controller receipt timestamps are batched and not used.',
                  'followup': 'Later reference to a posted room, or first visit to a posted room unseen in the recipient move history at exposure. Candidates, not verified adoption.',
                  'duplicates': 'Cross-agent overlap in unique visited rooms/undirected traversed edges, excluding start room. Shared corridors can be necessary.',
                  'cost': 'UTF-8 posted text and serialized captured board-page bytes; sum of direct board-tool reported durations (can overlap); all-phase recorded model tokens. No board-only token/dollar estimate.',
                  'causality': 'Observational audit. No per-message causal effects, adoption success rates, avoided-work counts or synthesis rates inferred.'}}
    (output / 'collaboration.json').write_text(json.dumps(report, indent=2) + '\n')
    write_csv(output / 'runs.csv', runs, list(runs[0]) if runs else ['tree'])
    for name, rows, fields in (
        ('posts.csv', posts, ['tree', 'agents', 'post_id', 'author', 'created_at', 'body', 'room_mentions', 'observed_peer_readers', 'peer_readers_count', 'possible_peer_readers', 'first_peer_exposure_at', 'self_exposure_observed', 'exact_copy_of_exposed_peer_post_ids']),
        ('followups.csv', followups, ['tree', 'agents', 'post_id', 'author', 'recipient', 'exposure_at', 'post_body', 'previously_unseen_posted_rooms', 'first_later_move_at', 'first_later_move_to', 'first_reference_at', 'reference_event_id', 'referenced_rooms', 'team_verified_win', 'recipient_verified_exit']),
        ('pages.csv', pages, ['tree', 'agents', 'agent', 'at', 'post_ids', 'bytes', 'source_message']),
    ):
        write_csv(output / name, rows, fields)
    if figures:
        plot_report(report, output)
    print(json.dumps({'cooperative_runs': len(cooperative), 'totals': total}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--plot', action='store_true', help='Write optional matplotlib PNG/SVG figures')
    args = parser.parse_args()
    main(args.root.resolve(), args.output.resolve(), args.plot)
