"""Check viewing, ratings and HLS measurements in a local rehearsal database."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from pilot_rebuffer import rebuffer
from pilot_startup import ROOT, startup_interval


def checks(session, events):
    reason, stalls, stall_ms = rebuffer(session, events)
    startup_ms = startup_interval(session, events)
    ratings_ok = all(type(session.get(key)) is int and 1 <= session[key] <= 5
                     for key in ('smoothness', 'clarity'))
    resources = session.get('hls_resources') or {}
    resource_status = resources.get('status', 'missing')
    segments = sum(resources.get('segment_requests_by_resolution', {}).values())
    complete = (session.get('environment') == 'study_rehearsal'
                and reason == 'da_xem_het' and startup_ms is not None
                and ratings_ok and resource_status == 'observed' and segments > 0)
    return {
        'session_id': session['session_id'],
        'participant_code': session.get('participant_code'),
        'configuration': session.get('configuration'),
        'viewing_status': reason,
        'startup_ms': startup_ms,
        'stall_count': stalls,
        'stall_ms': stall_ms,
        'ratings_ok': ratings_ok,
        'hls_status': resource_status,
        'hls_transfer_bytes': resources.get('observed_transfer_bytes'),
        'observed_segments': segments,
        'complete_rehearsal': complete,
    }


def inspect(database):
    if not database.is_file():
        return {'database_exists': False, 'complete_rehearsals': 0, 'sessions': []}
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        rows = []
        for sid, meta in db.execute('SELECT id, metadata FROM sessions ORDER BY rowid'):
            events = [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM events WHERE session_id=? ORDER BY rowid', (sid,))]
            rows.append(checks(json.loads(meta), events))
    return {'database_exists': True, 'complete_rehearsals': sum(r['complete_rehearsal'] for r in rows),
            'sessions': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'data/pilot/study-rehearsal.sqlite3')
    args = parser.parse_args()
    print(json.dumps(inspect(args.database), ensure_ascii=False, indent=2))
