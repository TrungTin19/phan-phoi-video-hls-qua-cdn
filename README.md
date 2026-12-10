# Phân phối video HLS qua CDN

Đồ án Điện toán đám mây của Nhóm 9 triển khai video bài giảng HLS qua Amazon S3 và CloudFront. Trình phát Video.js đo thời gian đến khung hình đầu, gián đoạn phát và trạng thái cache trên Android. Bộ thu gửi số đo qua API Gateway và Lambda vào một bucket dữ liệu riêng.

| Cấu hình | Phân đoạn | Cache CloudFront |
| --- | --- | --- |
| A | 6 giây | Tắt |
| B | 6 giây | Bật |
| C | 2 giây | Bật, cùng chính sách với B |

## Yêu cầu

- Python 3.11 trở lên. Workflow CI sử dụng Python 3.12 theo cấu hình kiểm tra của nhóm.
- PowerShell trên Windows và FFmpeg có `libx264`, `aac` và định dạng HLS để tạo học liệu.
- Trình duyệt có mạng để trang phát tải thư viện Video.js.
- Tài khoản AWS có quyền phù hợp chỉ cần khi đọc dashboard AWS hoặc triển khai tài nguyên. Luồng kiểm tra cục bộ không cần AWS.

## Cài đặt và chạy cục bộ

Từ PowerShell, chạy các lệnh sau sau khi có MP4 khoảng 300 giây với cả hình và tiếng. Xem [hướng dẫn tái tạo HLS](HLS_SETUP.md) để lấy gói từ S3 hoặc chuẩn bị video đầu vào. Thông tin về nguồn và giấy phép nằm trong [ghi chú học liệu](media/source/cs50-operators-NGUON.md). Nếu nhóm đã cấp quyền S3 và cung cấp sẵn gói, có thể lấy gói tương ứng rồi giải nén để có hai thư mục `seg-2s` và `seg-6s` dưới `media/hls-aligned`.

```powershell
git clone https://github.com/TrungTin19/phan-phoi-video-hls-qua-cdn.git
Set-Location phan-phoi-video-hls-qua-cdn
python --version
ffmpeg -version

# Đổi thành đường dẫn MP4 hợp lệ trên máy.
$video = 'D:\hoc-lieu\video-bai-giang.mp4'
# Nếu thư mục này đã có đủ hai gói, bỏ qua dòng tạo HLS.
& .\scripts\ffmpeg\build-aligned-hls.ps1 -Source $video -Output .\media\hls-aligned
.\Mo-trinh-phat-HLS.cmd
```

Chọn bộ HLS đã căn mốc trong trang phát. Giữ cửa sổ máy chủ cục bộ mở trong lúc xem và dùng Ctrl+C để dừng. Dùng `Mo-dashboard.cmd` nếu cần xem dashboard trên Windows.

## Cấu hình dashboard AWS

Mẫu [`.env.example`](.env.example) liệt kê tên biến. Các script đọc biến từ môi trường của tiến trình. Trên PowerShell, đặt biến cần dùng trước khi mở dashboard.

```powershell
$env:AWS_PROFILE = '<profile-đã-được-cấp-quyền>'
$env:AWS_DEFAULT_REGION = '<vùng-của-stack>'
$env:HLS_STACK_NAME = '<tên-stack>'
$env:HLS_DATA_BUCKET = '<tên-bucket-dữ-liệu>'
.\Mo-dashboard.cmd
```

Dashboard dùng `boto3` cho chế độ AWS. Chỉ cài phụ thuộc này nếu dùng chế độ đó. Lấy cấu hình bằng quyền AWS của từng người. Dữ liệu phiên xem, bí mật triển khai và đầu ra video sinh tự động được quản lý bên ngoài Git.

## Chạy kiểm tra

```powershell
# Cần bộ 300 giây tại media/hls-aligned cho lệnh mô phỏng này.
python -B scripts/check_local_lab.py
```

Kiểm tra cục bộ gửi yêu cầu mô phỏng cho A/B/C, kiểm kê playlist và phân đoạn, rồi kiểm tra lưu bản đo vào cơ sở dữ liệu tạm. Số liệu của lần mô phỏng dùng để xác minh chức năng của hệ thống.

Sau khi nhánh kiểm thử CloudFormation được gộp vào main, chạy thêm `python -m unittest discover -s tests -v` để kiểm tra chính sách A/B/C. Xem tab **Actions** để biết kết quả CI của commit đang dùng.

## Cấu trúc thư mục

| Đường dẫn | Nội dung |
| --- | --- |
| `src/player/` | Trang phát, giao diện thử nghiệm và đo phía trình duyệt |
| `src/collector/` | Kiểm tra và lưu bản đo |
| `src/dashboard/` và `scripts/dashboard.py` | Giao diện và chương trình phục vụ dashboard |
| `infra/cloudfront/` và `infra/s3/` | Template CloudFormation và công cụ tạo gói tải lên |
| `scripts/ffmpeg/` | Script tạo hai bộ HLS |
| `scripts/analysis/` | Đối soát và tổng hợp dữ liệu |
| `config/assignments.csv` | Mã và thứ tự xem dùng cho bản demo |

## Thành viên và phần việc

| Thành viên | Đầu việc chính |
| --- | --- |
| Đinh Tấn Minh | Học liệu, đóng gói HLS bằng FFmpeg và hướng dẫn tái tạo |
| Nguyễn Bá Hoài | Kiểm tra template CloudFormation và workflow CI |
| Huỳnh Trung Tín | Đối soát kết quả P01/P02, tổng hợp báo cáo và hướng dẫn sử dụng repo |

[Xem khai báo sử dụng AI](AI_USE.md).
