"""Build a local ZIP whose HLS paths match the planned S3 object keys."""
import argparse
import csv
import hashlib
import io
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
CONTENT_TYPES = {'.m3u8': 'application/vnd.apple.mpegurl', '.ts': 'video/mp2t'}


def playlist_entries(path, expected):
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    if not lines or lines[0] != '#EXTM3U':
        raise ValueError(f'Invalid HLS header in {path}')
    entries = [line.strip() for line in lines if line.strip() and not line.startswith('#')]
    if entries != expected:
        raise ValueError(f'Unexpected playlist references in {path}')
    return lines


def media_files(folder, seconds):
    variants = ['360p', '480p', '720p']
    master = folder / 'master.m3u8'
    playlist_entries(master, [f'{variant}/index.m3u8' for variant in variants])
    yield master
    segments = [f'part-{n:05d}.ts' for n in range(300 // seconds)]
    for variant in variants:
        directory = folder / variant
        playlist = directory / 'index.m3u8'
        lines = playlist_entries(playlist, segments)
        durations = [float(line.split(':', 1)[1].split(',', 1)[0])
                     for line in lines if line.startswith('#EXTINF:')]
        if (len(durations) != len(segments) or '#EXT-X-ENDLIST' not in lines
                or any(d != seconds for d in durations[:-1]) or not 0 < durations[-1] <= seconds):
            raise ValueError(f'Invalid segment durations or missing VOD end marker in {playlist}')
        yield playlist
        yield from (directory / segment for segment in segments)


def build(media, output, version):
    if not re.fullmatch(r'v[1-9][0-9]*', version):
        raise ValueError('Use a version such as v1 or v2')
    listing = io.StringIO(newline='')
    manifest = csv.writer(listing)
    manifest.writerow(['object_key', 'content_type', 'bytes', 'sha256'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
        temp = Path(temporary.name)
    try:
        with ZipFile(temp, 'w', ZIP_DEFLATED) as bundle:
            for config, seconds in [('A', 6), ('B', 6), ('C', 2)]:
                folder = media / f'seg-{seconds}s'
                for path in media_files(folder, seconds):
                    body = path.read_bytes()
                    if not body:
                        raise ValueError(f'Empty media file: {path}')
                    key = f'hls/{version}/{config}/{path.relative_to(folder).as_posix()}'
                    manifest.writerow([key, CONTENT_TYPES[path.suffix], len(body), hashlib.sha256(body).hexdigest()])
                    bundle.writestr(key, body)
            bundle.writestr('manifest.csv', listing.getvalue().encode('utf-8'))
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--media', type=Path, default=ROOT / 'media/hls-aligned')
    parser.add_argument('--output', type=Path, default=ROOT / 'results/hls-s3-v1.zip')
    parser.add_argument('--version', default='v1')
    args = parser.parse_args()
    build(args.media, args.output, args.version)
    print(args.output)
