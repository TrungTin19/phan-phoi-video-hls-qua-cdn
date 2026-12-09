"""Summarize offline CloudFront study exports. Pilot and official runs stay separate."""
import argparse
import csv
import json
import random
import re
from collections import Counter
from datetime import datetime
from itertools import groupby
from pathlib import Path
from statistics import median, quantiles
from uuid import UUID

from pilot_rebuffer import rebuffer
from pilot_startup import startup_interval

ROOT = Path(__file__).resolve().parents[2]
METRICS = ['stall_percent', 'startup_first_frame_ms', 'startup_fallback_ms',
           'stalls', 'had_stall', 'stall_ms', 'observed_transfer_bytes', 'smoothness', 'clarity']


def summarize(rows, metric):
    by_case = {case: {r['code']: r[metric] for r in rows
                     if r['configuration'] == case and r.get(metric) is not None}
               for case in 'ABC'}
    result = {}
    for left, right in ('BA', 'CB'):
        paired = sorted(by_case[left].keys() & by_case[right].keys())
        values = [by_case[left][code] - by_case[right][code] for code in paired]
        ci = None
        if len(values) >= 2:
            rng = random.Random(20261202)
            resamples = [median(rng.choices(values, k=len(values))) for _ in range(10000)]
            ordered = sorted(resamples)
            ci = [ordered[249], ordered[9749]]
        result[f'{left}-{right}'] = dict(pairs=len(values), median_difference=median(values) if values else None, ci95=ci)
    return result


def row_for(session, final, completed, min_hit_share):
    events = session['events']
    config = session['configuration']
    resource = session.get('hls_resources') or {}
    requests = resource.get('cache_requests') or []
    cache_status = 'missing'
    indices = [item for item in requests if item['path'].endswith('.m3u8')]
    segments = [item for item in requests if item['path'].endswith(('.ts', '.m4s'))]
    cache_hit_share = None
    if 'master.m3u8' in {item['path'] for item in indices} and any(
            item['path'].endswith('/index.m3u8') for item in indices) and segments and all(
            item['status'] in ('hit', 'miss', 'refresh') and not item['browser_cache'] for item in requests):
        cache_hit_share = sum(item['status'] == 'hit' for item in requests) / len(requests)
        satisfies = (all(item['status'] == 'miss' for item in requests) if config == 'A'
                     else cache_hit_share >= min_hit_share and any(item['status'] == 'hit' for item in segments))
        cache_status = 'verified' if satisfies else 'outside_policy'

    startup = startup_interval(session, events)
    ended = (final or completed) and session.get('end_reason') == 'ended'
    rebuffer_status, stalls, stall_ms = ('incomplete', None, None)
    if ended:
        rebuffer_status, stalls, stall_ms = rebuffer(session, events)
    ended_position = next((e['position_s'] for e in reversed(events) if e['type'] == 'ended'), None)
    if any(e['type'] == 'pause' and 0 < (e.get('position_s') or 0) < 295 for e in events):
        rebuffer_status = 'paused'
    valid = (ended and rebuffer_status == 'da_xem_het' and cache_status == 'verified'
             and isinstance(ended_position, (int, float)) and 295 <= ended_position <= 305)
    row = dict(code=session['participant_code'], trial=session['study_trial'], configuration=config,
               order=session['study_order'], carrier=session['carrier'], final=final, ended=ended,
               valid=valid, playback_status=rebuffer_status, cache_status=cache_status,
               cache_hit_share=cache_hit_share, end_reason=session.get('end_reason'),
               started_playback=startup is not None, byte_observation=resource.get('status'))
    row.update({metric: None for metric in METRICS})
    if valid:
        row.update(stall_percent=100 * stall_ms / (1000 * ended_position + stall_ms),
                   stalls=stalls, stall_ms=stall_ms, had_stall=int(stalls > 0),
                   observed_transfer_bytes=resource.get('observed_transfer_bytes') if resource.get('status') == 'observed' else None,
                   smoothness=session.get('smoothness') if final else None,
                   clarity=session.get('clarity') if final else None)
        metric = 'startup_first_frame_ms' if session['startup_method'] == 'first_video_frame' else 'startup_fallback_ms'
        row[metric] = startup
    return row


def describe(rows):
    output = {}
    for config in 'ABC':
        output[config] = {}
        for metric in METRICS:
            values = [r[metric] for r in rows if r['configuration'] == config and r[metric] is not None]
            output[config][metric] = dict(n=len(values), median=median(values) if values else None,
                                          quartiles=quantiles(values, n=4, method='inclusive')[::2] if len(values) >= 2 else None)
    return output


def read_export(source, phase, min_hit_share, *, media_version=None, excluded_sessions=()):
    attempts = []
    for folder in sorted({p.parent for p in source.rglob('*.json')}):
        final = folder / 'final.json'
        completed = folder / 'completed.json'
        progress = sorted(folder.glob('progress-*.json'))
        selected = next((path for path in [final, completed, *progress[::-1], folder / 'start.json']
                         if path.is_file()), None)
        if selected is None:
            continue
        session = json.loads(selected.read_text(encoding='utf-8'))
        if session.get('environment') != 'field_' + phase or session['session_id'] in excluded_sessions:
            continue
        if media_version and session.get('source') != f"/hls/{media_version}/{session['configuration']}/master.m3u8":
            continue
        attempts.append((datetime.fromisoformat(session['started_at']), session['session_id'],
                         row_for(session, selected == final, selected == completed, min_hit_share)))
    rows = [entry[2] for entry in sorted(attempts)]
    for _, group in groupby(sorted(rows, key=lambda r: (r['code'], r['trial'])), key=lambda r: (r['code'], r['trial'])):
        for index, row in enumerate(group):
            row['primary_attempt'] = index == 0
    return rows


def make_report(rows, phase, min_hit_share):
    primary = [row for row in rows if row['primary_attempt']]
    planned = 18 if phase == 'pilot' else 90
    carriers = sorted({r['carrier'] for r in primary})

    def counts(group):
        failed = sum(row['end_reason'] in ('error', 'play_rejected', 'view_timeout')
                     and not row['started_playback'] for row in group)
        measured = [r['had_stall'] for r in group if r['had_stall'] is not None]
        return dict(
            attempted=len(group), played=sum(r['started_playback'] for r in group),
            completed=sum(r['ended'] for r in group), valid=sum(r['valid'] for r in group),
            startup_failures=failed, incomplete_without_startup=sum(
                not r['final'] and not r['started_playback'] for r in group),
            startup_failure_rate=failed / len(group) if group else None,
            sessions_with_stalls=sum(measured), sessions_with_stalls_rate=sum(measured) / len(measured) if measured else None,
            cache_status=dict(Counter(r['cache_status'] for r in group)),
        )

    return dict(
        phase=phase, min_warm_hit_share=min_hit_share, scheduled=planned,
        **counts(primary), attempts_including_retries=len(rows),
        not_attempted=max(0, planned - len(primary)),
        counts_by_configuration={case: counts([r for r in primary if r['configuration'] == case]) for case in 'ABC'},
        by_configuration=describe(primary),
        by_carrier={carrier: describe([r for r in primary if r['carrier'] == carrier]) for carrier in carriers},
        paired={metric: summarize(primary, metric) for metric in METRICS},
    )


def plot_paired(report, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    fig, axis = plt.subplots(figsize=(7, 3.2), layout='constrained')
    axis.axvline(0, color='#84929c', linestyle='--', linewidth=1)
    for index, (contrast, result) in enumerate(report['paired']['stall_percent'].items()):
        pairs = result['pairs']
        if result['ci95']:
            axis.hlines(index, *result['ci95'], color='#205d7a', linewidth=2)
        if pairs:
            axis.scatter(result['median_difference'], index, color='#205d7a', zorder=2)
        axis.text(.98, index, f'n = {pairs}', transform=axis.get_yaxis_transform(), ha='right', va='bottom')
    axis.set_yticks([0, 1], ['B − A', 'C − B'])
    axis.set_ylim(-.5, 1.5)
    axis.set_xlabel('Chênh lệch tỷ lệ dừng đệm (điểm phần trăm)')
    axis.set_title('Chênh lệch ghép cặp và khoảng tin cậy 95%')
    fig.savefig(output, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshots', type=Path)
    parser.add_argument('--phase', required=True, choices=['pilot', 'official'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--min-warm-hit-share', type=float, default=1)
    parser.add_argument('--media-version', help='Only include sessions for this HLS version, e.g. v2')
    parser.add_argument('--exclude-session', type=UUID, action='append', default=[],
                        help='Exclude a documented technical session UUID before pairing; repeat for multiple sessions')
    parser.add_argument('--plot', type=Path, help='Optional PNG output (requires matplotlib)')
    args = parser.parse_args()
    if not args.snapshots.is_dir() or not 0 < args.min_warm_hit_share <= 1:
        parser.error('Use a snapshot directory and a hit-share threshold in (0, 1].')
    if args.media_version and not re.fullmatch(r'v[1-9][0-9]*', args.media_version):
        parser.error('Use a media version such as v2.')
    excluded = {str(sid) for sid in args.exclude_session}
    rows = read_export(args.snapshots, args.phase, args.min_warm_hit_share,
                       media_version=args.media_version, excluded_sessions=excluded)
    if not rows:
        parser.error('No field snapshots for this study phase.')
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / 'sessions.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = make_report(rows, args.phase, args.min_warm_hit_share)
    report['media_version_filter'] = args.media_version
    (args.output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    with (args.output / 'paired.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['metric', 'contrast', 'pairs', 'median_difference', 'ci95_low', 'ci95_high'])
        for metric, contrasts in report['paired'].items():
            for contrast, stats in contrasts.items():
                writer.writerow([metric, contrast, stats['pairs'], stats['median_difference'], *(stats['ci95'] or (None, None))])
    if args.plot:
        args.plot.parent.mkdir(parents=True, exist_ok=True)
        plot_paired(report, args.plot)


if __name__ == '__main__':
    main()
