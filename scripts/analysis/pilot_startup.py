"""Export pilot startup timings from the collector's SQLite database."""
import argparse
import csv
import json
import sqlite3
import statistics
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[2]


def startup_interval(session, events):
    method = session.get('startup_method')
    if method not in ('first_video_frame', 'playing_fallback'):
        return None
    origins = [e for e in events if e['type'] == 'play_request']
    frames = [e for e in events if e['type'] == method]
    if len(origins) != 1 or len(frames) != 1:
        return None
    start, frame = origins[0]['elapsed_ms'], frames[0]['elapsed_ms']
    if frame != session.get('startup_ms') or frame < start:
        return None
    return frame - start


def export(database, output):
    groups = defaultdict(list)
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        for sid, metadata in db.execute('SELECT id, metadata FROM sessions'):
            s = json.loads(metadata)
            events = [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM events WHERE session_id=? ORDER BY rowid', (sid,))]
            key = (s['environment'], s.get('configuration', ''), s['source'],
                   s['segment_seconds'], s.get('startup_method') or 'missing')
            groups[key].append(startup_interval(s, events))
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', dir=output.parent, delete=False,
                            newline='', encoding='utf-8-sig') as stream:
        temp = Path(stream.name)
        writer = csv.writer(stream)
        writer.writerow(['moi_truong', 'cau_hinh', 'playlist', 'doan_giay', 'moc_do',
                         'so_phien', 'do_duoc', 'thieu_hoac_lech_moc', 'min_ms', 'trung_vi_ms', 'max_ms'])
        for key, samples in sorted(groups.items()):
            values = [v for v in samples if v is not None]
            stats = (min(values), statistics.median(values), max(values)) if values else ('', '', '')
            writer.writerow([*key, len(samples), len(values), len(samples) - len(values), *stats])
    temp.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'data/pilot/sessions.sqlite3')
    parser.add_argument('--output', type=Path, default=ROOT / 'results/tables/khoi-phat-pilot.csv')
    args = parser.parse_args()
    export(args.database, args.output)
    print(args.output)
