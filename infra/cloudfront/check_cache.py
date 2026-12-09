"""Warm versioned B/C files and verify samples using CloudFront response headers."""
import argparse
import csv
import io
import re
from urllib.request import urlopen
from zipfile import ZipFile


def read_resource(url):
    with urlopen(url, timeout=20) as response:
        response.read()
        return response.headers['X-Cache'], response.headers['X-Amz-Cf-Pop']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origin', help='CloudFront distribution origin, e.g. https://d123.cloudfront.net')
    parser.add_argument('package', help='hls.zip with manifest.csv')
    parser.add_argument('--warm', action='store_true', help='Load all B/C resources before inspecting samples')
    args = parser.parse_args()
    origin = args.origin.rstrip('/')
    if not re.fullmatch(r'https://[a-z0-9]+\.cloudfront\.net', origin):
        parser.error('Use the HTTPS hostname assigned by CloudFront.')
    with ZipFile(args.package) as z:
        keys = [row['object_key'] for row in csv.DictReader(io.StringIO(z.read('manifest.csv').decode('utf-8')))]
    pattern = r'hls/v[1-9]\d*/([ABC])/(master\.m3u8|(?:360p|480p|720p)/(?:index\.m3u8|part-\d{5}\.ts))'
    if not keys or any(not re.fullmatch(pattern, key) for key in keys):
        parser.error('Invalid manifest HLS object key.')
    if args.warm:
        for key in keys:
            if key.split('/')[2] in 'BC':
                read_resource(f'{origin}/{key}')
    problems = 0
    for key in keys:
        if not key.endswith(('master.m3u8', 'index.m3u8', 'part-00000.ts')):
            continue
        case = key.split('/')[2]
        first, pop1 = read_resource(f'{origin}/{key}')
        second, pop2 = read_resource(f'{origin}/{key}')
        expected = 'Miss from cloudfront' if case == 'A' else 'Hit from cloudfront'
        print(f'{key:<51} {str(first):<24} {pop1 or "-":<12} {second} {pop2 or "-"}')
        problems += second != expected or (case == 'A' and first != expected)
    raise SystemExit(1 if problems else 0)


if __name__ == '__main__':
    main()
