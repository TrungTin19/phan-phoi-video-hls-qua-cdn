"""Serve the HLS cache experiment on loopback, using disk as the origin."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import webbrowser
import argparse
import csv
import json
import sqlite3
import ssl
import sys
import threading
from ipaddress import IPv4Address

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / 'media' / 'hls-aligned'
sys.path.insert(0, str(ROOT / 'src'))
from collector.pilot import store_session
sys.path.insert(0, str(ROOT / 'scripts' / 'analysis'))
from pilot_startup import export as export_startup
from pilot_rebuffer import export as export_rebuffer


def load_origin():
    return {p.relative_to(MEDIA).as_posix(): p for p in MEDIA.rglob('*')
            if p.is_file() and p.suffix in {'.m3u8', '.ts'}}


def load_assignments():
    path = ROOT / 'config' / 'assignments.csv'
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return {row['ma_nguoi_tham_gia']: row['thu_tu'] for row in csv.DictReader(stream)}


def validate_rehearsal(session, assignments):
    order = assignments.get(session.get('participant_code', ''))
    trial = session.get('study_trial')
    if (not order or session.get('study_order') != order or type(trial) is not int
            or not 1 <= trial <= len(order) or session.get('configuration') != order[trial - 1]
            or session.get('carrier') not in ('Viettel', 'VinaPhone', 'MobiFone', 'Khac')
            or session.get('segment_seconds') != (2 if order[trial - 1] == 'C' else 6)):
        raise ValueError('Invalid study assignment')
    if session.get('end_reason') == 'ended':
        for field in ('smoothness', 'clarity'):
            score = session.get(field)
            if type(score) is not int or not 1 <= score <= 5:
                raise ValueError('Missing viewing rating')


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        if self.path != '/api/pilot':
            return self.send_error(404)
        if self.headers.get_content_type() != 'application/json':
            return self.send_error(415)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1024 * 1024:
                return self.send_error(413)
            session = json.loads(self.rfile.read(size))
            if not isinstance(session, dict):
                raise ValueError('Expected a session')
            with self.server.report_lock:
                if session.get('environment') == 'study_rehearsal':
                    validate_rehearsal(session, self.server.assignments)
                    store_session(self.server.rehearsal_db, session)
                else:
                    store_session(self.server.pilot_db, session)
                    export_startup(self.server.pilot_db, self.server.tables / 'khoi-phat-pilot.csv')
                    export_rebuffer(self.server.pilot_db, self.server.tables / 'dung-dem-pilot.csv')
        except (ValueError, TypeError, RecursionError):
            return self.send_error(400, 'Invalid pilot session')
        except (sqlite3.Error, OSError):
            return self.send_error(503, 'Pilot database unavailable')
        self.send_response(204)
        self.end_headers()

    def do_HEAD(self):
        if urlsplit(self.path).path not in ('/src/player/', '/src/player/index.html', '/src/player/telemetry.js'):
            return self.send_error(404)
        super().do_HEAD()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/assignments':
            data = json.dumps(self.server.assignments).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if path in ('/src/player/', '/src/player/index.html', '/src/player/telemetry.js'):
            return super().do_GET()
        parts = path.split('/', 3)
        if len(parts) != 4 or parts[1] != 'lab' or parts[2] not in ('A', 'B', 'C'):
            return self.send_error(404)
        case, resource = parts[2:]
        key = ('seg-2s/' if case == 'C' else 'seg-6s/') + resource
        if key not in self.server.origin:
            return self.send_error(404)
        if case == 'A':
            data = self.server.origin[key].read_bytes()
            status = 'BYPASS'
        else:
            data = self.server.warm[key]
            status = 'HIT'
        self.send_response(200)
        self.send_header('Content-Type', 'video/mp2t' if key.endswith('.ts') else 'application/vnd.apple.mpegurl')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Lab-Cache', status)
        self.end_headers()
        self.wfile.write(data)


if __name__ == '__main__':
    from functools import partial

    parser = argparse.ArgumentParser()
    parser.add_argument('--cert')
    parser.add_argument('--key')
    parser.add_argument('--lan-ip', type=IPv4Address, help='Bind to one private IPv4 address for HTTPS rehearsal')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--full', action='store_true')
    mode.add_argument('--study', action='store_true')
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error('Provide both --cert and --key for HTTPS')
    if args.lan_ip and (not args.cert or not args.study or not any(
            str(args.lan_ip).startswith(prefix) for prefix in
            ('10.', '192.168.', *(f'172.{n}.' for n in range(16, 32))))):
        parser.error('--lan-ip requires a private IPv4 address, --study, --cert and --key')
    host = str(args.lan_ip or '127.0.0.1')
    with ThreadingHTTPServer((host, 0), partial(Handler, directory=ROOT)) as server:
        if args.cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(args.cert, args.key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
        server.pilot_db = ROOT / 'data' / 'pilot' / 'sessions.sqlite3'
        db_name = 'android-https-rehearsal.sqlite3' if args.lan_ip else 'study-rehearsal.sqlite3'
        server.rehearsal_db = ROOT / 'data' / 'pilot' / db_name
        server.assignments = load_assignments()
        server.report_lock = threading.Lock()
        server.tables = ROOT / 'results' / 'tables'
        server.origin = load_origin()
        server.warm = {key: path.read_bytes() for key, path in server.origin.items()}
        scheme = 'https' if args.cert else 'http'
        url = f'{scheme}://{host}:{server.server_port}/src/player/?cachelab=1'
        if args.full:
            url += '&full=1'
        if args.study:
            url += '&study=1'
        print('Trang thu A/B/C:', url, flush=True)
        if not args.lan_ip:
            webbrowser.open_new_tab(url)
        server.serve_forever()
