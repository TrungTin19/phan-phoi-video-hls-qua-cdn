"""Collect immutable snapshots without storing the participant access token."""
import base64
import hmac
import json
import os
import re
from datetime import datetime
from uuid import UUID

SESSION_FIELDS = {
    'session_id', 'environment', 'participant_code', 'carrier', 'study_order',
    'study_trial', 'configuration', 'segment_seconds', 'source', 'started_at',
    'events', 'startup_ms', 'startup_method', 'end_reason', 'hls_resources',
    'smoothness', 'clarity', 'play_error', 'preload',
}
EVENT_TYPES = {
    'play_request', 'play', 'playing', 'waiting', 'pause', 'seeking', 'seeked',
    'ended', 'error', 'visibility', 'online', 'offline', 'session_end',
    'first_video_frame', 'playing_fallback', 'checkpoint',
}


def access_code(seed, participant):
    return hmac.digest(seed.encode(), participant.encode(), 'sha256').hex()[:32]


def valid_resources(resources):
    if not isinstance(resources, dict):
        return False
    requests = resources.get('cache_requests', [])
    size = resources.get('observed_transfer_bytes')
    return (isinstance(requests, list) and len(requests) <= 1024
            and resources.get('requests', len(requests)) == len(requests)
            and (size is None or type(size) is int and 0 <= size <= 2**31)
            and all(isinstance(item, dict) and isinstance(item.get('path'), str)
                    and re.fullmatch(r'master\.m3u8|(?:360p|480p|720p)/(?:index\.m3u8|part-\d{5}\.ts)', item['path'])
                    and item.get('status') in ('hit', 'miss', 'refresh', 'unknown')
                    and type(item.get('browser_cache')) is bool
                    and all(item.get(field) is None or isinstance(item[field], str) and len(item[field]) <= 64
                            for field in ('pop', 'layer'))
                    for item in requests))


def accept(raw, assignments, store):
    if len(raw.encode('utf-8')) > 256 * 1024:
        return 413
    try:
        request = json.loads(raw)
        phase = request['phase']
        session = request.get('session')
        code = request.get('code') if phase == 'join' else session['participant_code']
        if not isinstance(code, str) or code not in assignments:
            return 403
        token = request.get('token')
        if not isinstance(token, str) or not hmac.compare_digest(
                token.encode(), access_code(os.environ['STUDY_TOKEN'], code).encode()):
            return 403
        study_phase = os.environ['STUDY_PHASE']
        if not code.startswith('S' if study_phase == 'official' else 'P'):
            return 403
        if phase == 'join':
            return 204
        revision = request['revision']
        if not isinstance(session, dict) or session.keys() - SESSION_FIELDS:
            return 400
        sid = session['session_id']
        if str(UUID(sid)) != sid:
            return 400
        order = assignments[code]
        trial = session['study_trial']
        if (session['environment'] != 'field_' + study_phase
                or type(trial) is not int or not 1 <= trial <= 3):
            return 400
        config = order[trial - 1]
        if (session['study_order'] != order or session['configuration'] != config
                or session['carrier'] not in ('Viettel', 'VinaPhone', 'MobiFone', 'Khac')
                or session['segment_seconds'] != (2 if config == 'C' else 6)
                or session['source'] != f'/hls/{os.environ["MEDIA_VERSION"]}/{config}/master.m3u8'
                or datetime.fromisoformat(session['started_at']).utcoffset() is None):
            return 400
        events = session['events']
        if (not isinstance(events, list) or not 1 <= len(events) <= 1000
                or events[0]['type'] != 'play_request'
                or not isinstance(revision, int) or isinstance(revision, bool)):
            return 400
        latest_time = 0
        for index, event in enumerate(events, 1):
            at = event['elapsed_ms']
            position = event.get('position_s')
            if (event['event_id'] != f'{sid}-{index}' or type(at) is not int
                    or not latest_time <= at <= 900000 or event['type'] not in EVENT_TYPES
                    or position is not None and (type(position) not in (int, float) or not 0 <= position <= 900)):
                return 400
            latest_time = at
        marker = session.get('startup_method')
        startup = session.get('startup_ms')
        if marker is not None or startup is not None:
            if (marker not in ('first_video_frame', 'playing_fallback') or type(startup) is not int
                    or not any(e['type'] == marker and e['elapsed_ms'] == startup for e in events)):
                return 400
        reason = session.get('end_reason')
        if 'hls_resources' in session and not valid_resources(session['hls_resources']):
            return 400
        if phase in ('final', 'completed'):
            if (revision != len(events) or reason not in ('ended', 'error', 'interrupted_startup',
                    'view_timeout', 'play_rejected', 'withdrawn') or events[-1]['type'] != 'session_end'
                    or events[-1].get('reason') != reason):
                return 400
            if phase == 'completed' and reason != 'ended':
                return 400
            if reason == 'ended' and not any(e['type'] == 'ended' for e in events):
                return 400
            if phase == 'final' and reason == 'ended' and any(
                    type(session.get(field)) is not int or not 1 <= session[field] <= 5
                    for field in ('smoothness', 'clarity')):
                return 400
            filename = f'{phase}.json'
        elif phase in ('start', 'progress') and not reason:
            if phase == 'start' and revision == 0 and len(events) == 1:
                filename = 'start.json'
            elif phase == 'progress' and revision == len(events):
                filename = f'progress-{revision:04d}.json'
            else:
                return 400
        else:
            return 400
        body = json.dumps(session, sort_keys=True, allow_nan=False).encode('utf-8')
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return 400
    key = f'{study_phase}/{code}/{trial}/{sid}/{filename}'
    return 204 if store(key, body) else 409


def handler(event, _):
    import boto3
    from botocore.exceptions import ClientError

    s3 = boto3.client('s3')
    bucket = os.environ['DATA_BUCKET']

    def store(key, body):
        try:
            s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType='application/json', IfNoneMatch='*')
        except ClientError as error:
            if error.response['ResponseMetadata']['HTTPStatusCode'] != 412:
                raise
            return s3.get_object(Bucket=bucket, Key=key)['Body'].read() == body
        return True

    raw = event.get('body') or ''
    try:
        if event.get('isBase64Encoded'):
            raw = base64.b64decode(raw, validate=True).decode('utf-8')
        status = accept(raw, json.loads(os.environ['ASSIGNMENTS']), store)
    except (UnicodeError, ValueError):
        status = 400
    except ClientError:
        status = 503
    return {'statusCode': status, 'headers': {'Cache-Control': 'no-store'}, 'body': ''}
