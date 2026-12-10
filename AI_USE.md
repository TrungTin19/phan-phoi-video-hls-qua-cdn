# Khai báo sử dụng AI

## Phần việc sử dụng

| Công cụ | Phạm vi |
| --- | --- |
| ChatGPT/Codex | Hỗ trợ soạn và biên tập báo cáo Word, dựng và chỉnh slide PowerPoint, soạn lời thoại và bảng phân công |
| ChatGPT/Codex | Hỗ trợ rà soát repo công khai, soạn README, mẫu cấu hình và hướng dẫn thao tác Git cho các thành viên |

Số đo P01/P02 trong báo cáo và slide được lấy từ phiếu kiểm tra Android của nhóm. Nhóm dùng chúng để mô tả các lượt đã kiểm chứng trên tuyến Viettel. Mục tiêu 50 lượt xem hợp lệ vẫn chưa đạt trong bộ dữ liệu dùng cho báo cáo.

## Kiểm chứng

- Codex đã đối chiếu lệnh README với các script trong repo công khai và chạy trình kiểm tra cục bộ trên bộ HLS có sẵn của bản nộp đầu.
- Huỳnh Trung Tín phụ trách xác nhận lại nội dung báo cáo và số liệu đối chiếu trước khi nộp. Người review PR kiểm tra hướng dẫn và kết quả kiểm tra đính kèm.
- Mỗi thành viên tự xác nhận công cụ, phần việc và cách kiểm chứng của mình nếu sử dụng AI trong PR riêng.

## Cuộc thử cục bộ

`python -B scripts/check_local_lab.py` kiểm tra phân phối HLS A/B/C và việc lưu bản đo mô phỏng. Kiểm tra CloudFormation được theo dõi riêng trong PR của thành viên phụ trách CI.
