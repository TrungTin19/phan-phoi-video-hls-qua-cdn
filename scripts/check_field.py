"""Offline acceptance checks for the field collection and analysis contracts."""
import json
import os
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src/collector'), str(ROOT / 'scripts/analysis')]
from field import accept, access_code
from field_results import make_report, read_export, summarize


class FieldChecks(unittest.TestCase):
    def test_assignment_and_duplicate_delivery(self):
        sid = str(uuid4())
        body = dict(token=access_code('secret', 'P01'), phase='start', revision=0, session=dict(
            session_id=sid, environment='field_pilot', participant_code='P01',
            carrier='Viettel', study_order='ABC', study_trial=1, configuration='A',
            segment_seconds=6, source='/hls/v1/A/master.m3u8',
            started_at='2026-12-02T00:00:00.000Z', events=[
                dict(event_id=f'{sid}-1', type='play_request', elapsed_ms=0, position_s=0)]))
        objects = {}

        def store(key, value):
            if key in objects and objects[key] != value:
                return False
            objects[key] = value
            return True

        with patch.dict(os.environ, {'STUDY_TOKEN': 'secret', 'STUDY_PHASE': 'pilot', 'MEDIA_VERSION': 'v1'}):
            self.assertEqual(accept(json.dumps(body), {'P01': 'ABC'}, store), 204)
            self.assertEqual(accept(json.dumps(body), {'P01': 'ABC'}, store), 204)
            self.assertEqual(len(objects), 1)
            self.assertNotIn(b'secret', next(iter(objects.values())))
            body['session']['carrier'] = 'MobiFone'
            self.assertEqual(accept(json.dumps(body), {'P01': 'ABC'}, store), 409)
            body['session']['configuration'] = 'B'
            self.assertEqual(accept(json.dumps(body), {'P01': 'ABC'}, store), 400)
            body['token'] = 'incorrect'
            self.assertEqual(accept(json.dumps(body), {'P01': 'ABC'}, store), 403)

    def test_pairs_use_same_people(self):
        rows = [dict(code='S01', configuration='A', stall_percent=1),
                dict(code='S01', configuration='B', stall_percent=3),
                dict(code='S02', configuration='B', stall_percent=9),
                dict(code='S02', configuration='C', stall_percent=2)]
        pairs = summarize(rows, 'stall_percent')
        self.assertEqual(pairs['B-A']['median_difference'], 2)
        self.assertEqual(pairs['C-B']['median_difference'], -7)
        self.assertEqual(pairs['B-A']['pairs'], 1)
        rows.append(dict(code='S02', configuration='A', stall_percent=7))
        self.assertEqual(summarize(rows, 'stall_percent')['B-A']['ci95'], [2, 2])

    def test_complete_and_interrupted_snapshots(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for trial, case in enumerate('ABC', 1):
                sid = str(uuid4())
                events = [dict(event_id=f'{sid}-{index}', type=kind, elapsed_ms=at, position_s=position)
                          for index, (kind, at, position) in enumerate((
                              ('play_request', 0, 0), ('playing', 100, 0),
                              ('first_video_frame', 110, 0), ('waiting', 200, .1),
                              ('playing', 400, .1), ('ended', 300310, 300),
                              ('session_end', 300311, 300)), 1)]
                events[-1]['reason'] = 'ended'
                cache = 'miss' if case == 'A' else 'hit'
                session = dict(session_id=sid, environment='field_pilot', participant_code='P01',
                               carrier='Viettel', study_order='ABC', study_trial=trial, configuration=case,
                               segment_seconds=2 if case == 'C' else 6, source=f'/hls/v1/{case}/master.m3u8',
                               started_at='2026-12-02T00:00:00.000Z', events=events,
                               startup_method='first_video_frame', startup_ms=110, end_reason='ended',
                               smoothness=4, clarity=5, hls_resources={'status': 'observed',
                               'observed_transfer_bytes': 200,
                               'cache_requests': [dict(path=path, status=cache, browser_cache=False)
                                                  for path in ('master.m3u8', '360p/index.m3u8', '360p/part-00000.ts')]})
                request = dict(token=access_code('secret', 'P01'), phase='final', revision=len(events), session=session)
                if case == 'C':
                    request.update(phase='progress', revision=4)
                    session.update(end_reason=None, events=events[:4])
                    session.pop('hls_resources')
                elif case == 'B':
                    request['phase'] = 'completed'
                    session.pop('smoothness')
                    session.pop('clarity')

                def save(key, body):
                    file = root / key
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(body)
                    return True

                with patch.dict(os.environ, {'STUDY_TOKEN': 'secret', 'STUDY_PHASE': 'pilot', 'MEDIA_VERSION': 'v1'}):
                    if case == 'A':
                        invalid = {**request, 'session': {**session, 'hls_resources': {'cache_requests': [{}]}}}
                        self.assertEqual(accept(json.dumps(invalid), {'P01': 'ABC'}, save), 400)
                    self.assertEqual(accept(json.dumps(request), {'P01': 'ABC'}, save), 204)
            rows = read_export(root, 'pilot', 1)
            report = make_report(rows, 'pilot', 1)
            self.assertEqual(report['attempted'], 3)
            self.assertEqual(report['valid'], 2)
            self.assertEqual(report['completed'], 2)
            self.assertEqual(report['startup_failures'], 0)
            self.assertEqual(report['counts_by_configuration']['A']['sessions_with_stalls_rate'], 1)
            self.assertEqual(report['paired']['stall_percent']['B-A']['pairs'], 1)
            self.assertEqual(report['paired']['clarity']['B-A']['pairs'], 0)
            self.assertEqual(report['paired']['stall_percent']['C-B']['pairs'], 0)
            self.assertEqual(len(read_export(root, 'official', 1)), 0)

    def test_export_skips_technical_trials_and_demo_before_selecting_primary(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            ids = [str(uuid4()) for _ in range(3)]
            for day, (sid, version, carrier) in enumerate(zip(ids, ['v1', 'v2', 'v2'],
                                                               ['Khac', 'MobiFone', 'Viettel']), 1):
                folder = root / sid
                folder.mkdir()
                session = dict(session_id=sid, environment='field_pilot', participant_code='P01',
                               carrier=carrier, study_order='ABC', study_trial=1, configuration='A',
                               source=f'/hls/{version}/A/master.m3u8', started_at=f'2026-12-0{day}T00:00:00Z',
                               events=[])
                (folder / 'start.json').write_text(json.dumps(session), encoding='utf-8')
            rows = read_export(root, 'pilot', 1, media_version='v2', excluded_sessions={ids[1]})
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['carrier'], 'Viettel')
            self.assertTrue(rows[0]['primary_attempt'])


if __name__ == '__main__':
    unittest.main()
