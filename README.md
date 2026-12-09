# Phân phối video HLS qua CDN

Đồ án nhóm 9 so sánh ba cấu hình phân phối video HLS trên Android qua mạng di động.

- Chạy `Mo-trinh-phat-HLS.cmd` trên Windows để mở trình phát cục bộ.
- Chạy `Mo-dashboard.cmd` để mở dashboard quản trị bằng Python 3.11 trở lên.
- Chạy `python -B scripts/check_local_lab.py` để kiểm tra luồng mô phỏng A/B/C và bộ thu dữ liệu.

[Mở trang thử nghiệm trên CloudFront](https://d206b3vvc8ma7e.cloudfront.net/study.html). Dashboard đọc AWS khi đã cài boto3 và có AWS profile được cấp quyền đọc bucket. Bảng phân lượt demo chỉ chứa mã quy ước và thứ tự A/B/C.

Dữ liệu thô, cấu hình triển khai riêng, video nguồn và ZIP sinh tự động được lưu bên ngoài Git. Thông tin học liệu và giấy phép nằm trong [ghi chú nguồn video](media/source/cs50-operators-NGUON.md).
