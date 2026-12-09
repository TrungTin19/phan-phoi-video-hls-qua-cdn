"""Local-only HLS study console. Start with Mo-dashboard.cmd."""
import csv
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import webbrowser
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts/analysis'), str(ROOT / 'src/collector')]
from field import access_code
from field_results import make_report, row_for

BASE = ROOT / 'src/dashboard'
STORE = ROOT / 'data/raw/dashboard'
BUCKET = os.getenv('HLS_DATA_BUCKET', 'nhom9-hls-pilot-data-fece2zfilcxy')
PHASES = {'technical', 'pilot', 'official'}
CSRF = secrets.token_urlsafe(32)
KEYS = {}
with (ROOT / 'config/assignments.csv').open(encoding='utf-8-sig') as f:
    ORDERS = {r['ma_nguoi_tham_gia']: r['thu_tu'] for r in csv.DictReader(f)}
with (BASE / 'technical.json').open(encoding='utf-8') as f:
    TECH = {r['id']: r for r in json.load(f)}


def confirm_admission(phase, code, token):
    try:
        with urlopen('https://d206b3vvc8ma7e.cloudfront.net/study-config.json', timeout=8) as response:
            config = json.load(response)
        if config['phase'] != phase or code not in config['assignments']:
            raise ValueError('Trang xem đang dùng đợt khác hoặc chưa phân mã này.')
        if not re.fullmatch(r'https://[a-z0-9]+\.execute-api\.ap-southeast-2\.amazonaws\.com/measure', config['endpoint']):
            raise ValueError('API trên trang xem chưa khớp cấu hình AWS của dự án.')
        body = json.dumps(dict(phase='join', code=code, token=token)).encode()
        request = Request(config['endpoint'], data=body, headers={'Content-Type':'application/json'})
        with urlopen(request, timeout=8) as response:
            if response.status != 204:
                raise ValueError('Trang xem chưa xác nhận mã truy cập.')
    except HTTPError as exc:
        if exc.code == 403:
            raise ValueError('AWS từ chối mã. Kiểm tra StudyToken và đợt đã chọn.') from exc
        raise ValueError('API thu dữ liệu chưa xác nhận được mã. Hãy thử lại.') from exc
    except (URLError, TimeoutError):
        # Some campus networks block CloudFront. Use the collector's read-only join operation.
        import boto3
        os.environ.setdefault('AWS_DEFAULT_REGION', 'ap-southeast-2')
        session = boto3.Session(region_name='ap-southeast-2')
        cf = session.client('cloudformation')
        stack = os.getenv('HLS_STACK_NAME', 'nhom9-hls-pilot')
        resources = cf.describe_stack_resources(StackName=stack)['StackResources']
        names = {r['LogicalResourceId']:r['PhysicalResourceId'] for r in resources}
        if names.get('Data') != BUCKET:
            raise ValueError('Stack và bucket dữ liệu không khớp.')
        body = json.dumps(dict(phase='join', code=code, token=token))
        reply = session.client('lambda').invoke(FunctionName=names['Collector'],
                    Payload=json.dumps({'body':body}).encode())
        with reply['Payload'] as stream:
            if json.load(stream).get('statusCode') != 204:
                raise ValueError('Bộ thu từ chối mã. Kiểm tra StudyToken và đợt đã chọn.')


def cache_path(phase):
    return STORE / f'{BUCKET}-{phase}.json'


def load(phase):
    path = cache_path(phase)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'updated': None, 'records': {}}


def sync(phase, client=None):
    if client is None:
        try:
            import boto3
        except ImportError:
            raise ValueError('Đồng bộ AWS cần boto3. Xem hướng dẫn trong README.md.')
        # The sign-in credential provider also creates a regional client on refresh.
        os.environ.setdefault('AWS_DEFAULT_REGION', 'ap-southeast-2')
        client = boto3.client('s3', region_name='ap-southeast-2')
    groups = {}
    prefix = phase + '/'
    for page in client.get_paginator('list_objects_v2').paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get('Contents', []):
            parts = obj['Key'].split('/')
            if len(parts) != 5:
                continue
            _, code, trial, sid, name = parts
            if code not in ORDERS or trial not in ('1', '2', '3'):
                continue
            if not re.fullmatch(r'(start|completed|final|progress-[0-9]{4})\.json', name):
                continue
            rank = (3 if name == 'final.json' else 2 if name == 'completed.json' else 1 if name.startswith('progress') else 0, name)
            if sid not in groups or rank > groups[sid][0]:
                groups[sid] = (rank, obj)
    previous = load(phase)['records']
    records = {}
    for sid, ((_, name), obj) in groups.items():
        old = previous.get(sid, {})
        if old.get('key') == obj['Key'] and old.get('etag') == obj['ETag']:
            records[sid] = old
            continue
        stream = client.get_object(Bucket=BUCKET, Key=obj['Key'])['Body']
        try:
            s = json.loads(stream.read())
        finally:
            stream.close()
        if s['environment'] != 'field_' + phase or s['session_id'] != sid:
            raise ValueError('Snapshot không khớp phiên hoặc đợt.')
        if s.get('source') != '/hls/v2/' + s['configuration'] + '/master.m3u8':
            continue
        records[sid] = dict(key=obj['Key'], etag=obj['ETag'], name=name, session=s, modified=obj['LastModified'].isoformat())
    STORE.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=STORE, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(dict(updated=datetime.now(timezone.utc).isoformat(), records=records), f)
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, cache_path(phase))
    finally:
        tmp.unlink(missing_ok=True)


def dataset(phase):
    raw = load('pilot' if phase == 'technical' else phase)
    rows = []
    for sid, entry in raw['records'].items():
        if (sid in TECH) != (phase == 'technical'):
            continue
        s = entry['session']
        name = entry['name']
        row = row_for(s, name == 'final.json', name == 'completed.json', 1)
        resource = s.get('hls_resources') or {}
        requests = resource.get('cache_requests', [])
        counts = Counter(x['status'] for x in requests)
        events = s['events']
        row.update(id=sid, at=s['started_at'], modified=entry['modified'], ms=s.get('startup_ms'),
                   hit=counts['hit'], miss=counts['miss'], method=s.get('startup_method'),
                   position=events[-1].get('position_s'), events=events, rating=s.get('smoothness'),
                   clarity_rating=s.get('clarity'), snapshot=name,
                   pop=', '.join(sorted({x['pop'] for x in requests if x.get('pop')})) or None,
                   raw_bytes=resource.get('observed_transfer_bytes'))
        rows.append(row)
    if phase == 'technical':
        seen = {r['id'] for r in rows}
        rows.extend(dict(r, evidence='Phiếu kiểm tra Android') for r in TECH.values() if r['id'] not in seen)
    rows.sort(key=lambda r: (datetime.fromisoformat(r['at']) if r.get('at')
                            else datetime.min.replace(tzinfo=timezone.utc), r['id']))
    seen = set()
    for r in rows:
        key = (r['code'], r['trial'])
        r['primary_attempt'] = key not in seen
        seen.add(key)
    orders = {c:o for c,o in ORDERS.items() if c.startswith('S' if phase=='official' else 'P')}
    if phase == 'technical':
        orders = {c:o for c,o in orders.items() if any(r['code']==c for r in rows)}
    report = None if phase == 'technical' else make_report(rows,phase,1)
    return dict(rows=rows, orders=orders, report=report, updated=raw['updated'])


def study_markdown(result):
    report = result['report']
    phase = 'Pilot' if report['phase'] == 'pilot' else 'Chính thức'
    def number(value):
        return '—' if value is None else f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')

    lines = [f'# Báo cáo thực nghiệm HLS · {phase}', '',
             'Bản đồng bộ S3 (UTC): ' + (result['updated'] or 'chưa đồng bộ'), '',
             '| Lên lịch | Đã thử | Phát được | Xem hết | Hợp lệ | Lần thử kể cả thử lại |',
             '| ---: | ---: | ---: | ---: | ---: | ---: |',
             '| ' + ' | '.join(str(report[k]) for k in
                 ('scheduled', 'attempted', 'played', 'completed', 'valid', 'attempts_including_retries')) + ' |', '',
             'Mỗi vị trí trong thứ tự xem của một người chỉ đóng góp lần thử đầu tiên.',
             'Ngưỡng tỷ lệ cache hit của B/C: ' + number(100 * report['min_warm_hit_share']) + '%.', '']
    if report['phase'] == 'official':
        lines += [f"Tiến độ thu thập: {report['valid']}/50 lượt hợp lệ.", '']
    lines += ['| Chỉ số | A · trung vị (n) | B · trung vị (n) | C · trung vị (n) |',
              '| --- | ---: | ---: | ---: |']
    metrics = {'stall_percent': 'Tỷ lệ dừng đệm (%)', 'stalls': 'Số lần dừng đệm',
               'startup_first_frame_ms': 'Khởi phát đến khung hình đầu (ms)',
               'startup_fallback_ms': 'Khởi phát theo sự kiện phát (ms)',
               'observed_transfer_bytes': 'Dung lượng quan sát (byte)',
               'smoothness': 'Độ mượt (1–5)', 'clarity': 'Độ rõ chữ (1–5)'}
    for key, label in metrics.items():
        values = [report['by_configuration'][c][key] for c in 'ABC']
        lines.append('| ' + label + ' | ' + ' | '.join(
            f"{number(v['median'])} ({v['n']})" for v in values) + ' |')
    lines += ['', '| Chỉ số | Cặp cấu hình | Số người đủ cặp | Trung vị chênh lệch | Khoảng tin cậy 95% |',
              '| --- | --- | ---: | ---: | --- |']
    for key, label in metrics.items():
        for contrast, stats in report['paired'][key].items():
            interval = stats['ci95']
            ci = ' đến '.join(map(number, interval)) if interval else '—'
            lines.append(f"| {label} | {contrast} | {stats['pairs']} | {number(stats['median_difference'])} | {ci} |")
    lines += ['', 'Chênh lệch được tính trong cùng người xem. Với tỷ lệ dừng đệm, đơn vị chênh lệch là điểm phần trăm.',
              'Dấu — biểu thị thiếu số đo hoặc chưa đủ cặp để ước lượng khoảng tin cậy.']
    return '\n'.join(lines) + '\n'


class Handler(BaseHTTPRequestHandler):
    def send(self, content, mime, status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def json(self, payload, status=200):
        self.send(json.dumps(payload, ensure_ascii=False).encode(), 'application/json; charset=utf-8', status)

    def local(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def do_GET(self):
        if not self.local():
            return self.json({'error':'Địa chỉ không hợp lệ'},403)
        url = urlsplit(self.path)
        if url.path in ('/', '/app.js','/style.css'):
            name,mime = {'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/style.css':('style.css','text/css')}[url.path]
            data = (BASE / name).read_bytes()
            return self.send(data.replace(b'__CSRF__',CSRF.encode()) if name=='index.html' else data,mime+'; charset=utf-8')
        phase = parse_qs(url.query).get('phase',['technical'])[0]
        if phase not in PHASES or url.path not in ('/data','/export','/summary','/paired','/report'):
            return self.json({'error':'Không tìm thấy'},404)
        try:
            result = dataset(phase)
            if url.path == '/report':
                if result['report'] is None:
                    return self.json({'error':'Chọn Pilot hoặc Chính thức.'},400)
                return self.send(study_markdown(result).encode(), 'text/markdown; charset=utf-8')
            if url.path == '/data':
                return self.json(result)
            if url.path == '/summary':
                return self.json(result['report'] or {'phase':'technical','source':'Kiểm tra kỹ thuật'})
            stream = io.StringIO(newline='')
            if url.path == '/paired':
                if result['report'] is None:
                    return self.json({'error':'Chọn đợt nghiên cứu để xuất so sánh ghép cặp.'},400)
                writer = csv.writer(stream)
                writer.writerow(['metric','contrast','pairs','median_difference','ci95_low','ci95_high'])
                for metric, contrasts in result['report']['paired'].items():
                    for contrast, stats in contrasts.items():
                        writer.writerow([metric,contrast,stats['pairs'],stats['median_difference'],*(stats['ci95'] or (None,None))])
                return self.send(stream.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8')
            cols = 'code trial configuration carrier end_reason primary_attempt valid cache_status ms method hit miss stalls stall_percent observed_transfer_bytes rating clarity_rating'.split()
            writer = csv.DictWriter(stream, cols, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(result['rows'])
            return self.send(stream.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8')
        except (OSError,ValueError,KeyError):
            return self.json({'error':'Không đọc được bản lưu cục bộ.'},500)

    def do_POST(self):
        if not self.local() or self.headers.get('X-Study-Token') != CSRF:
            return self.json({'error':'Phiên quản trị không hợp lệ.'},403)
        try:
            size = int(self.headers.get('Content-Length',0))
            if not 0 < size < 2048:
                raise ValueError('Yêu cầu không hợp lệ.')
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError('Yêu cầu không hợp lệ.')
            phase = payload['phase']
            if phase not in ('pilot','official'):
                raise ValueError('Chọn đợt pilot hoặc chính thức.')
            if self.path == '/sync':
                sync(phase)
                return self.json({'ok':True})
            if self.path != '/issue':
                return self.json({'error':'Không tìm thấy'},404)
            code = payload['code']
            if code not in ORDERS or not code.startswith('P' if phase=='pilot' else 'S'):
                raise ValueError('Mã tham gia không thuộc đợt đã chọn.')
            seed = payload.get('seed') or KEYS.get(phase)
            if not seed and phase == 'pilot' and os.name == 'nt':
                protected = Path(os.environ['LOCALAPPDATA']) / 'Nhom9-HLS/pilot-current.dpapi'
                if protected.is_file():
                    command = ("$ErrorActionPreference='Stop'; "
                               "$s=Get-Content -Raw -LiteralPath $env:HLS_DPAPI_FILE; "
                               "$k=ConvertTo-SecureString $s.Trim(); "
                               "[Net.NetworkCredential]::new('',$k).Password")
                    windows_env = {k:v for k,v in os.environ.items() if k.upper() != 'PSMODULEPATH'}
                    seed = subprocess.check_output(
                        ['powershell.exe','-NoProfile','-NonInteractive','-Command',command],
                        env={**windows_env,'HLS_DPAPI_FILE':str(protected)},
                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
                        stderr=subprocess.DEVNULL, text=True).strip()
            if not isinstance(seed,str) or not 24 <= len(seed) <= 128:
                raise ValueError('Nhập StudyToken của đúng đợt để mở chức năng cấp mã.')
            token = access_code(seed, code)
            confirm_admission(phase, code, token)
            KEYS[phase] = seed
            return self.json({'code':code,'token':token})
        except (ValueError,KeyError) as e:
            return self.json({'error':str(e)},400)
        except Exception as e:
            if self.path == '/issue':
                return self.json({'error':f'Chưa xác nhận được mã ({type(e).__name__}). Kiểm tra kết nối và quyền gọi Collector.'},503)
            return self.json({'error':f'Đồng bộ thất bại ({type(e).__name__}). Kiểm tra kết nối, AWS profile và quyền đọc bucket. Bản lưu trước vẫn dùng được.'},503)


if __name__ == '__main__':
    server = HTTPServer(('127.0.0.1',0), Handler)
    url = f'http://127.0.0.1:{server.server_port}/'
    print(url, flush=True)
    if '--no-browser' not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
