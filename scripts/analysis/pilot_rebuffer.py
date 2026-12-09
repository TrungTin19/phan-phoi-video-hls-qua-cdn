"""Export observed post-startup waiting intervals for completed pilot viewings."""
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from pilot_startup import ROOT, startup_interval


def rebuffer(session, events):
    if session.get('end_reason') == 'startup_measured':
        return 'chi_do_khoi_phat', None, None
    if startup_interval(session, events) is None:
        return 'thieu_moc_khoi_phat', None, None
    if session.get('end_reason') != 'ended' or not any(e['type'] == 'ended' for e in events):
        return 'phien_chua_xem_het', None, None

    started = False
    playback_confirmed = False
    playing = False
    waiting_since = None
    count = total = 0
    for event in events:
        kind, time = event['type'], event['elapsed_ms']
        if kind == 'offline' or (kind == 'visibility' and event.get('state') == 'hidden'):
            return 'mat_mang_hoac_an_tab', None, None
        if kind == session['startup_method']:
            started = True
        if kind == 'playing':
            playing = True
            playback_confirmed = True
        if kind == 'seeking':
            position = event.get('position_s')
            startup_seek = (not (started and playback_confirmed) and
                            isinstance(position, (float, int)) and 0 <= position <= 1)
            if not startup_seek:
                return 'co_tua_ngoai_quy_trinh', None, None
        if not started:
            continue
        if kind == 'waiting' and playing and waiting_since is None:
            waiting_since = time
        if kind in ('playing', 'pause', 'ended') and waiting_since is not None:
            if time > waiting_since:
                total += time - waiting_since
                count += 1
            waiting_since = None
        if kind == 'pause':
            playing = False
    if not playback_confirmed:
        return 'thieu_moc_phat', None, None
    return 'da_xem_het', count, total


def export(database, output):
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        rows = []
        for sid, meta in db.execute('SELECT id, metadata FROM sessions ORDER BY rowid'):
            session = json.loads(meta)
            events = [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM events WHERE session_id=? ORDER BY rowid', (sid,))]
            rows.append((sid, session['environment'], session.get('configuration', ''),
                         session['segment_seconds'], *rebuffer(session, events)))
    with output.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('session_id', 'moi_truong', 'cau_hinh', 'doan_giay',
                         'trang_thai', 'so_lan_dung_dem', 'tong_dung_dem_ms'))
        writer.writerows(rows)


if __name__ == '__main__':
    export(ROOT / 'data/pilot/sessions.sqlite3', ROOT / 'results/tables/dung-dem-pilot.csv')
