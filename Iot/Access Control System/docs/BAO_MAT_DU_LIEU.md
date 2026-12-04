# Bảo mật và bảo vệ dữ liệu khi đưa web ra Internet

Tài liệu mô tả dữ liệu nào nhạy cảm, nằm ở đâu, được bảo vệ ra sao và việc cần tự làm.

## 1. Dữ liệu nhạy cảm và biện pháp

| Dữ liệu | Nơi lưu | Biện pháp |
|---|---|---|
| Vector khuôn mặt (sinh trắc, 512 số) | Cột `face_embedding`, bảng `users` | **Mã hóa Fernet (AES-128-CBC + HMAC)** khóa `LAB_DATA_KEY`. Không lưu ảnh gốc. Không có API nào trả vector ra ngoài |
| Mật khẩu | `users.password_hash` | PBKDF2-HMAC-SHA256, có muối riêng mỗi tài khoản |
| Ảnh chụp người lạ / nghi giả mạo | `data/snapshots/` | Chỉ admin xem được; **tự xóa sau `LAB_SNAPSHOT_RETENTION_DAYS` ngày** (mặc định 30, 0 = giữ mãi) |
| Nhật ký ra vào, cảnh báo | `lab.db` | Chỉ admin xem; sinh viên chỉ xem được dữ liệu của mình |
| Phiên đăng nhập | Cookie | `HttpOnly`, `Secure` (qua HTTPS), `SameSite=Lax`, hết hạn sau 8 giờ |
| Token thiết bị và AI, khóa ký phiên | `.env` | Ngẫu nhiên, không có trong mã nguồn, `.env` bị gitignore |

## 2. Dữ liệu gửi cho bên thứ ba

| Bên nhận | Nhận gì | Cách giảm |
|---|---|---|
| Telegram | Nội dung cảnh báo và **ảnh chụp** | `LAB_NOTIFY_SEND_SNAPSHOT=false` để chỉ gửi chữ |
| ThingsBoard | Mã sinh viên, kết quả, độ tin cậy | `LAB_THINGSBOARD_ANONYMIZE_STUDENT_ID=true` để chỉ gửi mã băm ổn định (HMAC-SHA256, 12 ký tự) |
| Cloudflare | Toàn bộ lưu lượng web đi qua tunnel (Cloudflare giải mã được) | Chấp nhận khi dùng tunnel; không đưa dữ liệu quá nhạy cảm lên web |

## 3. Chống tấn công vào web công khai

- Khóa 15 phút sau 5 lần đăng nhập sai (cùng tài khoản, cùng địa chỉ) hoặc 20 lần sai từ một địa chỉ.
- Đường của board và AI (`card-scan`, `verify`, `session`, `exit`, `heartbeat`) và `/docs` bị ẩn với yêu cầu đến từ Internet.
- Header: `Strict-Transport-Security`, `X-Frame-Options: DENY`, `Content-Security-Policy`, `X-Content-Type-Options`, `Referrer-Policy`.

## 4. Khóa mã hóa: việc bắt buộc phải làm

1. **Sao lưu `LAB_DATA_KEY` ở nơi riêng** (không cùng chỗ với file `lab.db`). Mất khóa thì **không giải mã được vector khuôn mặt**, phải đăng ký lại khuôn mặt cho mọi sinh viên.
2. Sai khóa thì hệ thống coi như chưa đăng ký khuôn mặt (không trả dữ liệu rác).
3. Chưa đặt khóa thì vector vẫn lưu dạng thô và backend in cảnh báo lúc khởi động.
4. Sinh khóa mới:
   ```
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
5. Đổi khóa: giải mã bằng khóa cũ rồi mã hóa lại bằng khóa mới. Chưa có công cụ tự động, nên cách đơn giản nhất là đăng ký lại khuôn mặt.

## 5. Sao lưu

Dữ liệu nằm trong volume `lab-data` của Docker. Sao lưu cơ sở dữ liệu:

```bash
docker cp backend:/srv/data/lab.db ./lab-backup.db
```

File sao lưu chứa vector đã mã hóa nên vô dụng nếu thiếu khóa, nhưng vẫn chứa mã sinh viên, tên và nhật ký. Lưu ở nơi an toàn, không đưa lên git.

## 6. Việc chưa làm (để biết giới hạn)

- Chưa có xác thực hai bước cho admin.
- Nhật ký ra vào chưa có thời hạn xóa tự động (chỉ ảnh chụp có).
- Chưa mã hóa cả file `lab.db` và thư mục ảnh ở mức ổ đĩa. Nên bật BitLocker cho ổ chứa dữ liệu.
- Mật khẩu tối thiểu cho tài khoản thường vẫn là 6 ký tự.
- Ảnh khuôn mặt chỉ được xử lý để trích vector rồi bỏ; hãy thông báo và xin đồng ý của người dùng khi thu thập dữ liệu sinh trắc (xem Nghị định 13/2023/NĐ-CP về bảo vệ dữ liệu cá nhân).
