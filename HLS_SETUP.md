# Hướng dẫn tái tạo và lấy học liệu HLS

Tài liệu này hướng dẫn cách chuẩn bị video nguồn, tạo lại hai gói HLS (`seg-2s` và `seg-6s`) sau khi gỡ các tệp HLS phát sinh khỏi Git, và kiểm tra đường phát công khai của nhóm.

## 1. Yêu cầu

- **Hệ điều hành**: Windows với PowerShell.
  - Nếu PowerShell trên máy đang đặt ExecutionPolicy là `Restricted`, chạy script bằng `powershell -NoProfile -ExecutionPolicy Bypass -File ...`.
- **FFmpeg**: Có bộ mã hóa `libx264`, `aac` và muxer `hls` (cài trên Windows ví dụ qua `winget install -e --id Gyan.FFmpeg`).
- **Python 3.11+** (tùy chọn): Dùng khi chạy trình phát cục bộ (`Mo-trinh-phat-HLS.cmd`) hoặc kiểm tra phòng lab (`python -B scripts/check_local_lab.py`).

## 2. Nguồn học liệu và điều kiện sử dụng

### Học liệu chính của đồ án (CS50 Operators)

Chi tiết giấy phép và thông số nguồn được lưu tại [`media/source/cs50-operators-NGUON.md`](media/source/cs50-operators-NGUON.md):

- **Bài giảng gốc**: *Operators* — Doug Lloyd, Harvard CS50’s Introduction to Computer Science ([trang bài giảng](https://cs50.harvard.edu/x/shorts/operators/)).
- **Video MP4 gốc 720p**: `https://cdn.cs50.net/2017/fall/shorts/operators/operators-720p.mp4.download`
  - SHA-256 đối chiếu bản gốc: `a9181e1d939dfbdcaa16997b7a30834aa085fdbefd345fbdbbf21bd95095c636`
- **Giấy phép**: [CS50x CC BY-NC-SA 4.0](https://cs50.harvard.edu/x/license/) ([CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)). Chỉ sử dụng cho mục đích nghiên cứu phi thương mại và giữ nguyên ghi nguồn (xem [`media/source/cs50-operators-attribution.html`](media/source/cs50-operators-attribution.html)).
- **Đoạn trích chuẩn hóa 300 giây (`cs50-operators-5min-720p.mp4`)**: Cắt từ `00:06.34` đến `05:06.34` (300 giây), giữ tỷ lệ ảnh bằng viền trên/dưới ở độ phân giải `1280×720`, `25 fps`, mã hóa H.264 (`libx264`) + AAC (`48 kHz`).

Ví dụ lệnh cắt từ bản gốc `cs50-operators-720p-full.mp4` đặt trong `media/source/` (thư mục này đã cấu hình bỏ qua `*.mp4` trong `.gitignore`):

```powershell
ffmpeg -nostdin -v error -ss 6.34 -i .\media\source\cs50-operators-720p-full.mp4 -t 300 `
  -map 0:v:0 -map 0:a:0 `
  -vf "fps=25,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1" `
  -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 128k -ar 48000 -movflags +faststart `
  .\media\source\cs50-operators-5min-720p.mp4
```

### Học liệu dự phòng (MIT OCW 6.0001)

Nếu cần một đoạn clip 300 giây khác để kiểm thử kỹ thuật, có thể dùng script [`scripts/ffmpeg/prepare-mit-clip.ps1`](scripts/ffmpeg/prepare-mit-clip.ps1) (tải và cắt 300 giây từ bài giảng MIT OpenCourseWare theo giấy phép CC BY-NC-SA 4.0).

## 3. Tái tạo hai gói HLS (`seg-2s` và `seg-6s`)

Script [`scripts/ffmpeg/build-aligned-hls.ps1`](scripts/ffmpeg/build-aligned-hls.ps1) nhận đường dẫn video đầu vào (`-Source`) và thư mục đích chưa tồn tại (`-Output`):

```powershell
$video = '.\media\source\cs50-operators-5min-720p.mp4'
& .\scripts\ffmpeg\build-aligned-hls.ps1 -Source $video -Output .\media\hls-aligned
```

Nếu hệ thống chặn chạy script `.ps1` (`ExecutionPolicy Restricted`), dùng lệnh:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\ffmpeg\build-aligned-hls.ps1 `
  -Source .\media\source\cs50-operators-5min-720p.mp4 `
  -Output .\media\hls-aligned
```

### Ý nghĩa hai thư mục đầu ra

Cả hai gói được mã hóa từ cùng nguồn với GOP cố định 2 giây (`50` khung hình ở `25 fps`, `-flags +cgop -sc_threshold 0`) cho 3 mức chất lượng `360p` (`500k`), `480p` (`900k`), `720p` (`1500k`) và âm thanh AAC `96k`/`48 kHz`:

- **`seg-2s/`**: Gói HLS độ dài phân đoạn **2 giây** (`-hls_time 2`), dùng cho cấu hình **C** (bật cache CloudFront, phân đoạn ngắn).
- **`seg-6s/`**: Gói HLS độ dài phân đoạn **6 giây** (`-hls_time 6`), dùng cho cấu hình **A** (tắt cache CloudFront) và **B** (bật cache CloudFront).

Mỗi thư mục chứa `master.m3u8` và 3 thư mục con `360p/`, `480p/`, `720p/` (mỗi mức gồm `index.m3u8` và các tệp `part-%05d.ts`). Các thư mục phát sinh cục bộ (`/media/hls/`, `/media/hls-aligned/`, `/media/hls-study-v2/`) đều được bỏ qua trong `.gitignore`.

## 4. Kết quả tự kiểm tra

- **Ngày kiểm tra**: `2026-12-10`
- **Phiên bản FFmpeg**: `ffmpeg version 9.1-full_build-www.gyan.dev`
- **Video đầu vào kiểm tra**: `media/source/cs50-operators-5min-720p.mp4` (`1280×720`, `25 fps`, có hình và tiếng, thời lượng `300.000000` giây, cắt từ bản gốc CS50 Operators đã xác minh SHA-256).
- **Lệnh chạy kiểm tra** (xuất vào thư mục tạm `$env:TEMP` và giữ nguyên script `build-aligned-hls.ps1` không sửa đổi):

```powershell
$video = (Resolve-Path '.\media\source\cs50-operators-5min-720p.mp4').Path
$out = Join-Path $env:TEMP ("nhom09-hls-" + [guid]::NewGuid())
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\ffmpeg\build-aligned-hls.ps1 -Source $video -Output $out
```

- **Kết quả kiểm kê phân đoạn**:
  - `seg-2s/master.m3u8`: tồn tại, hợp lệ
    - `2 giây, 360p`: **150 phân đoạn**
    - `2 giây, 480p`: **150 phân đoạn**
    - `2 giây, 720p`: **150 phân đoạn**
  - `seg-6s/master.m3u8`: tồn tại, hợp lệ
    - `6 giây, 360p`: **50 phân đoạn**
    - `6 giây, 480p`: **50 phân đoạn**
    - `6 giây, 720p`: **50 phân đoạn**

## 5. Lấy hoặc kiểm tra gói trên CloudFront / S3

- **Đường phát demo công khai trên CloudFront** (ghi trong [`README.md`](README.md)):
  - Trang thử nghiệm: `https://d206b3vvc8ma7e.cloudfront.net/study.html`
  - Cấu hình hiện tại (`study-config.json`) dùng phiên bản `v2`, trỏ tới:
    - Cấu hình **A** (6 giây): `/hls/v2/A/master.m3u8`
    - Cấu hình **B** (6 giây): `/hls/v2/B/master.m3u8`
    - Cấu hình **C** (2 giây): `/hls/v2/C/master.m3u8`
  - **Kết quả kiểm tra ngày `2026-12-10`**: cả `master.m3u8`, `index.m3u8` (`360p`, `480p`, `720p`) và phân đoạn `part-00000.ts` của cả **A**, **B** (50 phân đoạn/mức, gói 6 giây) và **C** (150 phân đoạn/mức, gói 2 giây) đều phản hồi HTTP `200`.
### Lấy gói HLS từ S3 để chạy cục bộ

Trên S3, học liệu được đặt theo cấu hình `A/B/C`. Công cụ chạy cục bộ đọc thư mục theo thời lượng phân đoạn. Lấy cấu hình B cho gói 6 giây và cấu hình C cho gói 2 giây.

Chạy ở thư mục gốc của repo. Thay tên bucket, phiên bản và AWS profile bằng thông tin nhóm cấp.

```powershell
$bucket = 'TEN_BUCKET_HOC_LIEU'
$version = 'v2'
$profile = 'TEN_AWS_PROFILE'
$local = '.\media\hls-aligned'

aws s3 sync "s3://$bucket/hls/$version/B/" "$local\seg-6s" --profile $profile
if ($LASTEXITCODE -ne 0) { throw 'Tải gói 6 giây thất bại.' }

aws s3 sync "s3://$bucket/hls/$version/C/" "$local\seg-2s" --profile $profile
if ($LASTEXITCODE -ne 0) { throw 'Tải gói 2 giây thất bại.' }

foreach ($package in 'seg-6s', 'seg-2s') {
    $playlist = Join-Path $local "$package\master.m3u8"
    if (-not (Test-Path -LiteralPath $playlist -PathType Leaf)) {
        throw "Thiếu playlist: $playlist"
    }
}

python -B scripts/check_local_lab.py
```

Kết quả mong đợi với bộ học liệu 300 giây của nhóm là A và B có 154 tệp mỗi cấu hình, C có 454 tệp. Tệp tải về nằm trong `media/hls-aligned/` và đã được `.gitignore` bỏ qua.
