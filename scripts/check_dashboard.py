"""Exercise the HTTP dashboard and S3 snapshot selection with isolated data."""
import io
import json
import tempfile
import threading
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import dashboard as d


class FixtureS3:
    def __init__(self):
        self.objects = {}
        self.fail = False

    def get_paginator(self, name):
        assert name == 'list_objects_v2'
        return self

    def paginate(self, Bucket, Prefix):
        yield {'Contents': [dict(Key=k, ETag=k, LastModified=datetime.now(timezone.utc))
                            for k in self.objects if k.startswith(Prefix)]}

    def get_object(self, Bucket, Key):
        if self.fail:
            raise OSError('Simulated read failure')
        return {'Body': io.BytesIO(json.dumps(self.objects[Key]).encode())}


def check():
    from uuid import uuid4
    with tempfile.TemporaryDirectory() as tmp:
        d.STORE = Path(tmp)
        assert len(d.dataset('technical')['rows']) == 9
        assert d.dataset('pilot')['report']['attempted'] == 0
        assert len(d.dataset('official')['orders']) == 30
        client = FixtureS3()
        sample = dict(environment='field_pilot', participant_code='P01', study_trial=1,
                      configuration='A', study_order='ABC', carrier='Viettel',
                      source='/hls/v2/A/master.m3u8', started_at='2026-12-06T02:00:00Z',
                      events=[dict(type='play_request', elapsed_ms=0, position_s=0)])
        for sid in [next(iter(d.TECH)), str(uuid4()), str(uuid4())]:
            client.objects[f'pilot/P01/1/{sid}/start.json'] = dict(sample, session_id=sid)
        d.sync('pilot',client)
        report = d.dataset('pilot')['report']
        assert report['attempted'] == 1 and report['attempts_including_retries'] == 2
        assert report['valid'] == 0 and len(d.dataset('technical')['rows']) == 9
        before = d.cache_path('pilot').read_bytes()
        client.objects[f'pilot/P01/1/{sid}/final.json'] = dict(sample, session_id=sid)
        client.fail = True
        try:
            d.sync('pilot',client)
        except OSError:
            pass
        else:
            raise AssertionError('Failed sync should report failure')
        assert d.cache_path('pilot').read_bytes() == before
        server = d.HTTPServer(('127.0.0.1',0), d.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            for path in ['/', '/app.js','/style.css','/data?phase=pilot','/export?phase=pilot','/summary?phase=official']:
                with urlopen(base+path) as response:
                    assert response.status == 200 and response.read()
            with urlopen(base+'/report?phase=pilot') as response:
                report_text = response.read().decode()
                assert '| 18 | 1 |' in report_text and 'B-A' in report_text and 'P01' not in report_text
            payload = json.dumps(dict(code='P03',phase='pilot',seed='demo-only-012345678901234567890')).encode()
            req = Request(base+'/issue', data=payload)
            try:
                urlopen(req)
            except HTTPError as err:
                assert err.code == 403
            else:
                raise AssertionError('Request without CSRF token was accepted')
            req.add_header('X-Study-Token',d.CSRF)
            with patch.object(d, 'confirm_admission', side_effect=ValueError('Rejected')):
                try:
                    urlopen(req)
                except HTTPError as err:
                    assert err.code == 400 and 'pilot' not in d.KEYS
                else:
                    raise AssertionError('Unconfirmed code was issued')
            with patch.object(d, 'confirm_admission') as admission:
                token = json.load(urlopen(req))['token']
                assert token == d.access_code(json.loads(payload)['seed'],'P03')
                admission.assert_called_once_with('pilot','P03',token)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    check()
    print('Dashboard HTTP, phase isolation, repeat attempts, atomic refresh and access code checks passed.')
