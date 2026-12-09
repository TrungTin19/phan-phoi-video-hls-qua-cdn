[CmdletBinding()]
param(
    [string]$SourceFile,
    [ValidateRange(0,86400)][int]$StartSeconds = 600,
    [string]$OutputDirectory = (Join-Path $PSScriptRoot '../../media/source')
)
$ErrorActionPreference = 'Stop'
$sourceUrl = 'https://archive.org/download/MIT6.0001F16/MIT6_0001F16_Lecture_01_300k.mp4'
$page = 'https://ocw.mit.edu/courses/6-0001-introduction-to-computer-science-and-programming-in-python-fall-2016/resources/lecture-1-what-is-computation/'
$license = 'https://creativecommons.org/licenses/by-nc-sa/4.0/'
$ffmpeg = (Get-Command ffmpeg -CommandType Application -ErrorAction Stop).Source
$ffprobe = (Get-Command ffprobe -CommandType Application -ErrorAction Stop).Source
function Read-Media([string]$Path) {
    $json = & $ffprobe -v error -show_streams -show_format -of json $Path
    if ($LASTEXITCODE -ne 0) { throw "Cannot read media: $Path" }
    $json | ConvertFrom-Json
}
$dir = [IO.Directory]::CreateDirectory($OutputDirectory).FullName
$tmp = [IO.Directory]::CreateDirectory((Join-Path $dir ([guid]::NewGuid().ToString()))).FullName
try {
    if (!$SourceFile) {
        $SourceFile = Join-Path $tmp 'source.mp4'
        Invoke-WebRequest -Uri $sourceUrl -OutFile $SourceFile -UseBasicParsing
    }
    $inputPath = (Resolve-Path -LiteralPath $SourceFile).Path
    $meta = Read-Media $inputPath
    $video = $meta.streams | Where-Object codec_type -eq video | Select-Object -First 1
    if (!$video -or !($meta.streams | Where-Object codec_type -eq audio)) { throw 'Video and audio required.' }
    if ([double]$meta.format.duration -lt ($StartSeconds + 300)) { throw 'Select an earlier start time.' }
    $label = if ($video.height -lt 720) { 'demo-only' } else { 'review' }
    $name = "mit-60001-lecture01-$StartSeconds-$label"
    $clip = Join-Path $tmp "$name.mp4"
    $out = Join-Path $dir "$name.mp4"
    $credit = Join-Path $dir "$name-source.txt"
    if ((Test-Path -LiteralPath $out) -or (Test-Path -LiteralPath $credit)) { throw "Output already exists: $name" }
    & $ffmpeg -nostdin -v error -ss $StartSeconds -i $inputPath -t 300 -map 0:v:0 -map 0:a:0 -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -movflags +faststart $clip
    if ($LASTEXITCODE -ne 0) { throw 'Encoding failed.' }
    $result = Read-Media $clip
    if ([math]::Abs([double]$result.format.duration - 300) -gt 1) { throw 'Unexpected clip duration.' }
    $note = "What is Computation? | Dr. Ana Bell | MIT OpenCourseWare | Fall 2016`n$page`nCC BY-NC-SA 4.0 | $license`nExcerpt starts at $StartSeconds seconds, duration 300 seconds. Re-encoded as H.264/AAC. Shared under the same license.`nSource resolution: $($video.width)x$($video.height). Classification: $label. Check slide readability on Android before study use."
    $note | Set-Content (Join-Path $tmp 'credit.txt') -Encoding UTF8
    Move-Item -LiteralPath $clip -Destination $out
    Move-Item -LiteralPath (Join-Path $tmp 'credit.txt') -Destination $credit
    Write-Output "$out | $($video.width)x$($video.height) | $label"
} finally {
    foreach ($file in Get-ChildItem -LiteralPath $tmp -File) { Remove-Item -LiteralPath $file.FullName }
    [IO.Directory]::Delete($tmp)
}

