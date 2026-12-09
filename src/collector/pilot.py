import json
import sqlite3
from contextlib import closing
from uuid import UUID


def store_session(path, session):
    """Commit one completed pilot session and its events as a single transaction."""
    if not isinstance(session, dict):
        raise ValueError('Expected a session')
    sid = session.get('session_id')
    if not isinstance(sid, str) or str(UUID(sid)) != sid:
        raise ValueError('Invalid session ID')
    events = session.get('events')
    if (not all(isinstance(session.get(k), str) for k in ('environment', 'source'))
            or session.get('segment_seconds') not in (2, 6)
            or session.get('configuration', '') not in ('', 'A', 'B', 'C')
            or session.get('startup_method') not in (None, 'first_video_frame', 'playing_fallback')):
        raise ValueError('Invalid trial configuration')
    if not isinstance(events, list) or not events or not session.get('end_reason'):
        raise ValueError('Missing completed session')
    rows = []
    previous = -1
    for index, event in enumerate(events, start=1):
        if not isinstance(event, dict) or event.get('event_id') != f'{sid}-{index}':
            raise ValueError('Invalid event ID')
        elapsed = event.get('elapsed_ms')
        if not isinstance(event.get('type'), str):
            raise ValueError('Missing event type')
        if type(elapsed) is not int or elapsed < max(0, previous):
            raise ValueError('Invalid event time')
        previous = elapsed
        rows.append((event['event_id'], sid, json.dumps(event, sort_keys=True, allow_nan=False)))
    if events[-1].get('type') != 'session_end' or events[-1].get('reason') != session['end_reason']:
        raise ValueError('Missing session end')
    metadata = json.dumps({k: v for k, v in session.items() if k != 'events'}, sort_keys=True, allow_nan=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, metadata TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, payload TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT metadata FROM sessions WHERE id=?', (sid,)).fetchone()
        if old:
            stored = db.execute('SELECT id, session_id, payload FROM events WHERE session_id=? ORDER BY rowid', (sid,)).fetchall()
            if old[0] != metadata or stored != rows:
                raise ValueError('Conflicting session')
            return
        db.execute('INSERT INTO sessions VALUES (?,?)', (sid, metadata))
        db.executemany('INSERT INTO events VALUES (?,?,?)', rows)
