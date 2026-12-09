param(
    [string]$Source = (Join-Path $PSScriptRoot '../../media/source/hls-cdn-demo-720p.mp4'),
    [string]$Output = (Join-Path $PSScriptRoot '../../media/hls-aligned'),
    [string]$FFmpeg = 'ffmpeg',
    [ValidateRange(1,60)][int]$FramesPerSecond = 25
)
$ErrorActionPreference = 'Stop'
$encoder = (Get-Command $FFmpeg -CommandType Application -ErrorAction Stop).Source
$inputFile = (Resolve-Path -LiteralPath $Source).Path
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if (Test-Path -LiteralPath $destination) { throw "Output already exists: $destination" }
$parent = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
$stage = $parent.CreateSubdirectory('hls-build-' + [guid]::NewGuid().ToString('N'))
foreach ($seconds in 2,6) {
    $folder = $stage.CreateSubdirectory("seg-${seconds}s")
    Push-Location -LiteralPath $folder.FullName
    try {
        $reference = $null
        foreach ($height in 360,480,720) {
            [void]$folder.CreateSubdirectory("${height}p")
        }
        # Fixed two-second GOP for both experiments keeps the encoding comparable.
        $gop = 2 * $FramesPerSecond
        $rates = '500k','900k','1500k'
        $sizes = '640:360','854:480','1280:720'
        $master = @('#EXTM3U','#EXT-X-VERSION:6','#EXT-X-INDEPENDENT-SEGMENTS')
        foreach ($i in 0..2) {
            $height = @(360,480,720)[$i]
            $arguments = @('-nostdin','-v','error','-i',$inputFile,'-map','0:v:0','-map','0:a:0','-vf',"fps=$FramesPerSecond,scale=$($sizes[$i]),setsar=1",'-b:v',$rates[$i],
            '-c:v','libx264','-pix_fmt','yuv420p','-flags','+cgop','-g',$gop,'-keyint_min',$gop,'-sc_threshold','0',
            '-c:a','aac','-b:a','96k','-ar','48000','-max_muxing_queue_size','8192','-f','hls','-hls_time',$seconds,'-hls_playlist_type','vod',
            '-hls_flags','independent_segments','-hls_segment_filename',"${height}p/part-%05d.ts","${height}p/index.m3u8")
            & $encoder @arguments
            if ($LASTEXITCODE -ne 0) { throw "Encoding failed in $folder" }
            $variant = Join-Path $folder.FullName "${height}p"
            $playlist = Get-Content -LiteralPath (Join-Path $variant 'index.m3u8')
            $times = @($playlist | Where-Object { $_ -like '#EXTINF:*' })
            $segments = @($playlist | Where-Object { $_ -and !$_.StartsWith('#') })
            if (!$times.Count -or $times.Count -ne $segments.Count -or $playlist -notcontains '#EXT-X-ENDLIST') { throw "Incomplete playlist: $variant" }
            $peak = 0
            for ($j=0; $j -lt $segments.Count; $j++) {
                $length = (Get-Item -LiteralPath (Join-Path $variant $segments[$j])).Length
                $duration = [double]::Parse($times[$j].Substring(8).TrimEnd(','),[cultureinfo]::InvariantCulture)
                if ($length -eq 0 -or $duration -le 0) { throw "Invalid segment: $($segments[$j])" }
                $peak = [math]::Max($peak,[math]::Ceiling(8*$length/$duration))
            }
            $master += "#EXT-X-STREAM-INF:BANDWIDTH=$peak,RESOLUTION=$($sizes[$i].Replace(':','x'))","${height}p/index.m3u8"
            if ($reference -and ($reference -join '|') -ne ($times -join '|')) { throw "Unaligned variants: $variant" }
            $reference = $times
        }
        $master | Set-Content -LiteralPath 'master.m3u8' -Encoding ascii
    } finally {
        Pop-Location
    }
}
[IO.Directory]::Move($stage.FullName,$destination)
Write-Output $destination
