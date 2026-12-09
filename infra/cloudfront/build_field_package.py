"""Build an offline CloudFormation template and a versioned HLS upload package."""
import argparse
import csv
import io
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'infra/s3'))
from build_upload_bundle import build


def ref(name):
    return {'Ref': name}


def attr(name, key):
    return {'Fn::GetAtt': [name, key]}


def sub(template):
    return {'Fn::Sub': template}


def resource(kind, **properties):
    return {'Type': 'AWS::' + kind, 'Properties': properties}


def assignments():
    with (ROOT / 'config/assignments.csv').open(encoding='utf-8-sig') as stream:
        return {row['ma_nguoi_tham_gia']: row['thu_tu'] for row in csv.DictReader(stream)}


def write_rendition_summary(archive, summary, version):
    with ZipFile(archive) as bundle, summary.open('w', encoding='utf-8-sig', newline='') as stream:
        manifest = csv.DictReader(io.StringIO(bundle.read('manifest.csv').decode('utf-8')))
        sizes = {row['object_key']: int(row['bytes']) for row in manifest}
        writer = csv.writer(stream)
        writer.writerow(['configuration', 'resolution', 'segment_count', 'duration_s', 'mux_average_kbps', 'mux_peak_kbps'])
        for case in 'ABC':
            for resolution in ('360p', '480p', '720p'):
                prefix = f'hls/{version}/{case}/{resolution}/'
                lines = bundle.read(prefix + 'index.m3u8').decode('utf-8-sig').splitlines()
                durations = [float(line.split(':', 1)[1].split(',', 1)[0]) for line in lines if line.startswith('#EXTINF:')]
                parts = [sizes[prefix + line] for line in lines if line and not line.startswith('#')]
                total_time = sum(durations)
                average = sum(parts) * 8 / total_time / 1000
                peak = max(size * 8 / duration / 1000 for size, duration in zip(parts, durations, strict=True))
                writer.writerow([case, resolution, len(parts), total_time, round(average, 2), round(peak, 2)])


def template():
    media = attr('Media', 'RegionalDomainName')
    media_arn = attr('Media', 'Arn')
    data_arn = attr('Data', 'Arn')
    no_cache = '4135ea2d-6df8-44a3-9df3-4b5a84be39ad'
    block_public = dict(BlockPublicAcls=True, BlockPublicPolicy=True,
                        IgnorePublicAcls=True, RestrictPublicBuckets=True)
    behavior = dict(TargetOriginId='Media', ViewerProtocolPolicy='redirect-to-https',
                    AllowedMethods=['GET', 'HEAD'], CachedMethods=['GET', 'HEAD'],
                    Compress=False, ResponseHeadersPolicyId=ref('BrowserPolicy'))
    cache_behaviors = [dict(behavior, PathPattern=sub('/hls/${MediaVersion}/' + config + '/*'),
                            CachePolicyId=no_cache if config == 'A' else ref('WarmPolicy'))
                       for config in 'ABC']
    resources = {
        'Media': resource('S3::Bucket', PublicAccessBlockConfiguration=block_public),
        'Data': {'DeletionPolicy': 'Retain', 'UpdateReplacePolicy': 'Retain',
                 **resource('S3::Bucket', PublicAccessBlockConfiguration=block_public)},
        'OriginAccess': resource('CloudFront::OriginAccessControl', OriginAccessControlConfig=dict(
            Name=sub('${AWS::StackName}-media'), OriginAccessControlOriginType='s3',
            SigningBehavior='always', SigningProtocol='sigv4')),
        'WarmPolicy': resource('CloudFront::CachePolicy', CachePolicyConfig=dict(
            Name=sub('${AWS::StackName}-warm'), MinTTL=0, DefaultTTL=ref('WarmTTL'), MaxTTL=ref('WarmTTL'),
            ParametersInCacheKeyAndForwardedToOrigin=dict(
                EnableAcceptEncodingGzip=False, EnableAcceptEncodingBrotli=False,
                HeadersConfig={'HeaderBehavior': 'none'}, CookiesConfig={'CookieBehavior': 'none'},
                QueryStringsConfig={'QueryStringBehavior': 'none'}))),
        'BrowserPolicy': resource('CloudFront::ResponseHeadersPolicy', ResponseHeadersPolicyConfig=dict(
            Name=sub('${AWS::StackName}-browser'), ServerTimingHeadersConfig={'Enabled': True, 'SamplingRate': 100},
            CustomHeadersConfig={'Items': [{'Header': 'Cache-Control', 'Value': 'no-store', 'Override': True}]})),
        'Cdn': resource('CloudFront::Distribution', DistributionConfig=dict(
            Enabled=True, DefaultRootObject='study.html', HttpVersion='http2',
            Origins=[dict(Id='Media', DomainName=media, OriginAccessControlId=ref('OriginAccess'),
                          S3OriginConfig={'OriginAccessIdentity': ''})],
            DefaultCacheBehavior=dict(behavior, CachePolicyId=no_cache), CacheBehaviors=cache_behaviors)),
        'MediaPolicy': resource('S3::BucketPolicy', Bucket=ref('Media'), PolicyDocument={
            'Version': '2012-10-17', 'Statement': [{
                'Effect': 'Allow', 'Principal': {'Service': 'cloudfront.amazonaws.com'},
                'Action': 's3:GetObject', 'Resource': {'Fn::Join': ['', [media_arn, '/*']]},
                'Condition': {'StringEquals': {'AWS:SourceArn': sub('arn:${AWS::Partition}:cloudfront::${AWS::AccountId}:distribution/${Cdn}')}}}]}),
        'CollectorRole': resource('IAM::Role',
            AssumeRolePolicyDocument={'Version': '2012-10-17', 'Statement': [
                {'Effect': 'Allow', 'Principal': {'Service': 'lambda.amazonaws.com'}, 'Action': 'sts:AssumeRole'}]},
            Policies=[{'PolicyName': 'StudySnapshots', 'PolicyDocument': {
                'Version': '2012-10-17', 'Statement': [{'Effect': 'Allow', 'Action': ['s3:PutObject', 's3:GetObject'],
                    'Resource': {'Fn::Join': ['', [data_arn, '/', ref('StudyPhase'), '/*']]}}]}}]),
        'Collector': resource('Lambda::Function', Handler='index.handler', Runtime='python3.12',
            Role=attr('CollectorRole', 'Arn'), Timeout=10, MemorySize=128,
            Code={'ZipFile': (ROOT / 'src/collector/field.py').read_text(encoding='utf-8')},
            Environment={'Variables': {'DATA_BUCKET': ref('Data'), 'ASSIGNMENTS': json.dumps(assignments()),
                         'STUDY_PHASE': ref('StudyPhase'), 'STUDY_TOKEN': ref('StudyToken'),
                         'MEDIA_VERSION': ref('MediaVersion')}}),
        'Api': resource('ApiGatewayV2::Api', Name=sub('${AWS::StackName}-collector'), ProtocolType='HTTP',
            CorsConfiguration=dict(AllowOrigins=[sub('https://${Cdn.DomainName}')],
                                   AllowMethods=['POST'], AllowHeaders=['content-type'], MaxAge=300)),
        'Integration': resource('ApiGatewayV2::Integration', ApiId=ref('Api'), IntegrationType='AWS_PROXY',
            IntegrationUri=attr('Collector', 'Arn'), PayloadFormatVersion='2.0'),
        'Route': resource('ApiGatewayV2::Route', ApiId=ref('Api'), RouteKey='POST /measure',
            Target=sub('integrations/${Integration}')),
        'Stage': resource('ApiGatewayV2::Stage', ApiId=ref('Api'), StageName='$default', AutoDeploy=True,
            DefaultRouteSettings={'ThrottlingRateLimit': 2, 'ThrottlingBurstLimit': 10}),
        'ApiPermission': resource('Lambda::Permission', Action='lambda:InvokeFunction', FunctionName=ref('Collector'),
            Principal='apigateway.amazonaws.com',
            SourceArn=sub('arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${Api}/*/POST/measure')),
    }
    return {
        'AWSTemplateFormatVersion': '2010-09-09',
        'Description': 'HLS study. Deploy only after confirming a zero-cost AWS account.',
        'Parameters': {
            'StudyToken': {'Type': 'String', 'NoEcho': True, 'MinLength': 24, 'MaxLength': 128},
            'StudyPhase': {'Type': 'String', 'AllowedValues': ['pilot', 'official'], 'Default': 'pilot'},
            'MediaVersion': {'Type': 'String', 'Default': 'v1', 'AllowedPattern': 'v[1-9][0-9]*'},
            'WarmTTL': {'Type': 'Number', 'Default': 86400, 'MinValue': 60, 'MaxValue': 604800},
        },
        'Resources': resources,
        'Outputs': {name: {'Value': value} for name, value in {
            'MediaBucket': ref('Media'), 'DataBucket': ref('Data'), 'DistributionId': ref('Cdn'),
            'Player': sub('https://${Cdn.DomainName}/study.html'),
            'Endpoint': sub('${Api.ApiEndpoint}/measure'),
        }.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--media', type=Path, default=ROOT / 'media/hls-aligned')
    parser.add_argument('--version', default='v1')
    parser.add_argument('--phase', choices=['pilot', 'official'], default='pilot')
    parser.add_argument('--endpoint', help='Existing stack Endpoint output, used to write study-config.json')
    parser.add_argument('--reuse-hls', action='store_true', help='Keep the existing hls.zip when adding the endpoint or moving to official collection')
    parser.add_argument('--attribution', type=Path, help='Trusted local HTML fragment for visible media attribution')
    args = parser.parse_args()
    if args.endpoint:
        endpoint = urlsplit(args.endpoint)
        if endpoint.scheme != 'https' or not endpoint.hostname or endpoint.username or endpoint.path != '/measure':
            parser.error('Use the HTTPS Endpoint output from CloudFormation.')
    if args.reuse_hls:
        existing = json.loads((args.output / 'stack.json').read_text(encoding='utf-8'))
        if existing['Parameters']['MediaVersion']['Default'] != args.version or not (args.output / 'hls.zip').is_file():
            parser.error('Existing HLS archive and stack must use the same media version.')
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.reuse_hls:
        build(args.media, args.output / 'hls.zip', args.version)
    write_rendition_summary(args.output / 'hls.zip', args.output / 'renditions.csv', args.version)
    stack = template()
    stack['Parameters']['MediaVersion']['Default'] = args.version
    stack['Parameters']['StudyPhase']['Default'] = args.phase
    (args.output / 'stack.json').write_text(json.dumps(stack, indent=2), encoding='utf-8')
    target = args.output / 'player'
    target.mkdir(exist_ok=True)
    for name in ('study.js', 'telemetry.js'):
        shutil.copyfile(ROOT / 'src/player' / name, target / name)
    attribution = args.output / 'attribution.html'
    if args.attribution and args.attribution.resolve() != attribution.resolve():
        shutil.copyfile(args.attribution, attribution)
    footer = attribution.read_text(encoding='utf-8') if attribution.is_file() else ''
    page = (ROOT / 'src/player/study.html').read_text(encoding='utf-8')
    (target / 'study.html').write_text(page.replace('<!-- MEDIA_ATTRIBUTION -->', footer), encoding='utf-8')
    if args.endpoint:
        prefix = 'P' if args.phase == 'pilot' else 'S'
        config = dict(endpoint=args.endpoint, phase=args.phase, version=args.version,
                      assignments={code: order for code, order in assignments().items() if code.startswith(prefix)})
        (target / 'study-config.json').write_text(json.dumps(config), encoding='utf-8')
    else:
        (target / 'study-config.json').unlink(missing_ok=True)
    print(args.output)


if __name__ == '__main__':
    main()
