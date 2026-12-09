"""Run the field webpage with simulated cache headers and temporary local storage."""
import argparse
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from local_cache_lab import ROOT, load_assignments, load_origin

from collector.field import accept, access_code

ASSETS = {'/': ('study.html', 'text/html; charset=utf-8'),
          '/study.html': ('study.html', 'text/html; charset=utf-8'),
          '/study.js': ('study.js', 'text/javascript; charset=utf-8'),
          '/telemetry.js': ('telemetry.js', 'text/javascript; charset=utf-8')}


class RehearsalHandler(BaseHTTPRequestHandler):
    def respond(self, status, body=b'', content_type='text/plain', timing=None):
        self.send_response(status)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        if timing:
            self.send_header('Server-Timing', timing)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ASSETS:
            name, kind = ASSETS[path]
            return self.respond(200, (ROOT / 'src/player' / name).read_bytes(), kind)
        if path == '/study-config.json':
            config = dict(phase='rehearsal', version='v1', endpoint='/measure',
                          assignments=self.server.assignments)
            return self.respond(200, json.dumps(config).encode(), 'application/json')
        parts = path.split('/', 4)
        if len(parts) != 5 or parts[:3] != ['', 'hls', 'v1'] or parts[3] not in ('A', 'B', 'C'):
            return self.respond(404)
        case, asset = parts[3:]
        media = self.server.origin.get(('seg-2s/' if case == 'C' else 'seg-6s/') + asset)
        if media is None:
            return self.respond(404)
        kind = 'video/mp2t' if media.suffix == '.ts' else 'application/vnd.apple.mpegurl'
        metadata = 'cdn-cache-miss' if case == 'A' else 'cdn-cache-hit,cdn-hit-layer;desc="EDGE"'
        return self.respond(200, media.read_bytes(), kind, metadata + ',cdn-pop;desc="LOCAL-REHEARSAL"')

    def do_POST(self):
        if self.path != '/measure':
            return self.respond(404)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 256 * 1024:
                return self.respond(413)
            raw = self.rfile.read(size).decode('utf-8')
        except ValueError:
            return self.respond(400)

        def store(key, body):
            path = self.server.folder / key
            with self.server.lock:
                if path.is_file():
                    return path.read_bytes() == body
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
                return True

        return self.respond(accept(raw, self.server.assignments, store))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    token = token_urlsafe(24)
    os.environ.update(STUDY_TOKEN=token, STUDY_PHASE='rehearsal', MEDIA_VERSION='v1')
    with TemporaryDirectory(prefix='hls-field-rehearsal-') as folder, ThreadingHTTPServer(
            ('127.0.0.1', args.port), RehearsalHandler) as server:
        server.folder = Path(folder)
        server.lock = threading.Lock()
        server.origin = load_origin()
        server.assignments = {k: v for k, v in load_assignments().items() if k.startswith('P')}
        print(f'Open http://127.0.0.1:{server.server_port}/ with P01 and access code {access_code(token, "P01")}', flush=True)
        print(f'Temporary rehearsal data: {server.folder}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.exit(0)


if __name__ == '__main__':
    main()
