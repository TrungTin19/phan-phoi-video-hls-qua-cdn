"""Verify local HLS delivery and the collector without writing research data."""
import argparse
import io
import json
import subprocess
import threading
from collections import Counter
from datetime import datetime, timezone
from http.client import HTTPResponse
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

from local_cache_lab import ROOT, Handler, load_assignments, load_origin
from check_rehearsal import inspect


def request(server, path, session=None):
    method = 'POST' if session is not None else 'GET'
    headers = [f'{method} {path} HTTP/1.1', 'Host: localhost', 'Connection: close']
    body = b''
    if session is not None:
        body = json.dumps(session).encode()
        headers.extend(['Content-Type: application/json', f'Content-Length: {len(body)}'])
    input_stream = io.BytesIO(('\r\n'.join(headers) + '\r\n\r\n').encode() + body)
    output_stream = io.BytesIO()
    socket = SimpleNamespace(makefile=lambda *_: input_stream, sendall=output_stream.write)

    class QuietHandler(Handler):
        def log_message(self, *_):
            pass

    QuietHandler(socket, ('127.0.0.1', 0), server, directory=ROOT)
    output_stream.seek(0)
    response = HTTPResponse(SimpleNamespace(makefile=lambda *_: output_stream))
    response.begin()
    return response.status, response.headers, response.read()


def hls_check(server, ffmpeg):
    for config, seconds, cache in [('A', 6, 'BYPASS'), ('B', 6, 'HIT'), ('C', 2, 'HIT')]:
        total = 0
        queue = ['master.m3u8']
        seen = set()
        while queue:
            path = queue.pop()
            if path in seen:
                continue
            seen.add(path)
            status, headers, body = request(server, f'/lab/{config}/{path}')
            origin = server.origin[f'seg-{seconds}s/{path}']
            assert status == 200 and headers['X-Lab-Cache'] == cache
            assert headers['Cache-Control'] == 'no-store' and body == origin.read_bytes() and body
            if path.endswith('.m3u8'):
                prefix = path.rpartition('/')[0]
                entries = [line for line in body.decode('utf-8-sig').splitlines() if line and not line.startswith('#')]
                assert len(entries) == (3 if path == 'master.m3u8' else (50 if seconds == 6 else 150))
                queue.extend(f'{prefix}/{name}' if prefix else name for name in entries)
                if ffmpeg and config != 'B' and path != 'master.m3u8':
                    subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', origin.name,
                                    '-map', '0:v:0', '-map', '0:a:0', '-max_muxing_queue_size', '8192',
                                    '-f', 'null', '-'], cwd=origin.parent, check=True, timeout=90)
            total += 1
        assert total == (154 if seconds == 6 else 454)
        print(f'{config}: {total} files, {cache}')


def collector_check(server):
    status, _, data = request(server, '/api/assignments')
    assert status == 200
    assignments = json.loads(data)
    assert len(assignments) == 36
    assert Counter(order for code, order in assignments.items() if code.startswith('S')) == {
        order: 5 for order in ('ABC', 'ACB', 'BAC', 'BCA', 'CAB', 'CBA')
    }
    code = 'P02'
    for trial, config in enumerate(assignments[code], 1):
        sid = str(uuid4())
        events = [
            dict(event_id=f'{sid}-{index}', type=kind, elapsed_ms=time, position_s=position)
            for index, (kind, time, position) in enumerate([
                ('play_request', 0, 0), ('playing', 20, 0), ('first_video_frame', 25, 0),
                ('waiting', 100, 0.1), ('playing', 350, 0.1), ('ended', 300220, 299.8),
                ('session_end', 300221, 299.8)
            ], 1)
        ]
        events[-1]['reason'] = 'ended'
        session = dict(session_id=sid, environment='study_rehearsal', started_at=datetime.now(timezone.utc).isoformat(),
                       source=f'/lab/{config}/master.m3u8', configuration=config,
                       participant_code=code, study_order=assignments[code], study_trial=trial, carrier='Viettel',
                       segment_seconds=2 if config == 'C' else 6, end_reason='ended', smoothness=4, clarity=5,
                       startup_ms=25, startup_method='first_video_frame', events=events,
                       hls_resources=dict(status='observed', observed_transfer_bytes=12000,
                                          segment_requests_by_resolution={'480p': 3}))
        assert request(server, '/api/pilot', session)[0] == 204
        assert request(server, '/api/pilot', session)[0] == 204
        assert request(server, '/api/pilot', dict(session, clarity=0))[0] == 400
    result = inspect(server.rehearsal_db)
    assert len(result['sessions']) == result['complete_rehearsals'] == 3
    assert all(row['stall_count'] == 1 and row['stall_ms'] == 250 for row in result['sessions'])
    print('Collector: three simulated sessions saved once each; invalid scores rejected.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ffmpeg', help='Optional executable for decoding all six variant playlists')
    args = parser.parse_args()
    origin = load_origin()
    with TemporaryDirectory() as folder:
        server = SimpleNamespace(origin=origin, warm={name: path.read_bytes() for name, path in origin.items()},
                                 report_lock=threading.Lock(), assignments=load_assignments(),
                                 rehearsal_db=Path(folder) / 'self-check.sqlite3')
        hls_check(server, args.ffmpeg)
        collector_check(server)
