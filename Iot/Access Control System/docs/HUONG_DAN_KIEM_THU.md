# Hướng dẫn kiểm thử hệ thống thật (từ trường hợp tốt nhất đến xấu nhất)

Làm theo thứ tự: mỗi cấp chỉ bắt đầu khi cấp trước đã đạt. Ở mỗi ca ghi rõ **thao tác**, **kỳ vọng** (trên OLED, Web, Serial) và **cách quay về trạng thái ban đầu**.

## 0. Chuẩn bị

| Việc | Lệnh / cách làm |
|---|---|
| Backend | `cd backend`, kích hoạt `.venv`, `uvicorn app.main:app --host 0.0.0.0 --port 8080` |
| AI | `cd ai_service`, `.\start_ai.ps1 -Camera "http://192.168.1.195:81/stream"` (camera của board) |
| Kiểm tra AI | <http://localhost:5050/api/ai/health> phải có `"status":"ok"` |
| Web | <http://localhost:8080>, mở sẵn 3 tab: **Tổng quan**, **Nhật ký**, **Cảnh báo** |
| Serial board | PlatformIO Monitor (115200) cổng COM6, đóng nếu đang nạp firmware |
| Dữ liệu | Có ít nhất: SV A (thẻ, PIN, khuôn mặt, lịch hôm nay); SV B (thẻ, PIN, lịch **không** có hôm nay); SV C (thẻ chưa đặt PIN, dùng để thử thu hồi) |

Lệnh Serial tiện dùng: `status` (trạng thái), `door?` (đọc cảm biến cửa), `i2c` (dò PCF8574 bàn phím 0x20 và OLED), `uid XXXXXXXX` (giả lập quẹt thẻ, khi chưa có đầu đọc), `open` (mở khóa thử relay).

Ngưỡng cần nhớ (đều cấu hình được): PIN sai tối đa **3 lần/phiên**; **5 lần sai trong 10 phút** thì khóa thẻ (**5 → 15 → 30 phút**); thời gian nhập PIN **30 giây**; chờ quét mặt **30 giây**; cạy cửa sau **5 giây** ân hạn (tối đa 1 cảnh báo/60 giây); cửa mở quá **30 giây** báo mở quá lâu.

---

## Cấp 1: Phần cứng cơ bản (chưa cần Backend)

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 1.1 | Khởi động | Cấp nguồn board | OLED hiện "Cho quet the"; Serial báo kết nối Wi-Fi và IP |
| 1.2 | I²C | Serial: `i2c` | Thấy 0x20 (PCF8574) và OLED (0x3C) |
| 1.3 | Bàn phím | Bấm lần lượt 0-9, A-D, `*`, `#` | Ký tự hiện đúng; `*` xóa; không dính phím |
| 1.4 | Relay | Serial: `open` | Relay đóng, khóa nhả, tự khóa lại sau 8 giây |
| 1.5 | Cảm biến cửa | Serial: `door?`, đóng rồi mở cửa | Đổi trạng thái đúng chiều (đóng = GND). Sai chiều thì chỉnh `DOOR_OPEN_LEVEL` |
| 1.6 | Nút trong | Bấm nút mở cửa phía trong | Relay đóng, Nhật ký ghi sự kiện mở từ bên trong |

## Cấp 2: Luồng hạnh phúc (happy path)

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 2.1 | Heartbeat | Chờ 10 giây | Tab Tổng quan: thiết bị **online**, relay tắt, cửa đóng |
| 2.2 | Thẻ + PIN + mặt (SV A) | Quẹt thẻ → nhập PIN đúng, `#` → nhìn camera, làm theo hướng dẫn | OLED: nhập PIN, quét mặt, mở khóa. Nhật ký: `card_scan`, `pin_ok`, `scan_face`, `door_unlocked`. **Không có cảnh báo** |
| 2.3 | Mở rồi đóng cửa | Mở cửa trong 8 giây, đóng lại | Nhật ký: `door_opened`, `door_closed`, `door_locked` |
| 2.4 | Mở từ xa | Web → Điều khiển → Mở cửa (có lý do) | Relay đóng, Nhật ký ghi quản trị viên và lý do |
| 2.5 | Người dùng chưa đặt PIN | Quẹt thẻ SV C (chưa có PIN) | Đi thẳng sang quét mặt (không hỏi PIN) |

## Cấp 3: Sai thao tác của người dùng thật

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 3.1 | PIN sai 1 lần | Quẹt thẻ A, nhập PIN sai | OLED "SAI PIN / Con 2 lan thu", cho nhập lại, chưa cảnh báo |
| 3.2 | Bỏ dở PIN | Quẹt thẻ, đứng yên 30 giây | OLED "HET GIO", về chờ thẻ, Nhật ký ghi hết thời gian |
| 3.3 | Hủy PIN | Gõ vài số rồi bấm `*` | Ô PIN được xóa, không gửi lên Backend |
| 3.4 | PIN quá ngắn | Bấm `#` khi dưới 4 số | OLED "Can 4-8 chu so", không gửi |
| 3.5 | Mặt không khớp | Thẻ A + PIN đúng, nhưng người khác đứng trước camera | Từ chối `face_mismatch`, cửa không mở, ghi Nhật ký |
| 3.6 | Che camera / không có mặt | Thẻ + PIN đúng, che camera | OLED gợi ý (không thấy mặt / lại gần); sau 30 giây hết giờ, cửa không mở |
| 3.7 | Ảnh in / màn hình điện thoại | Đưa ảnh khuôn mặt A trước camera | Bị chống giả mạo chặn, không mở cửa (ghi chú điểm PAD trong Nhật ký) |

## Cấp 4: Phân quyền và thẻ

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 4.1 | Ngoài lịch, **không ai duyệt** | Quẹt thẻ SV B (hôm nay không có lịch), không bấm gì | OLED "CHO DUYET" đếm ngược 120 s; Telegram có tin kèm nút; hết 2 phút OLED "HET GIO", nhật ký `approval_timeout` |
| 4.1b | Ngoài lịch, **từ chối** | Quẹt thẻ, bấm ❌ Từ chối (Telegram hoặc Web) | OLED "TU CHOI / Admin khong duyet", nhật ký `approval_rejected`, thẻ không bị khóa |
| 4.1c | Ngoài lịch, **duyệt lần này** | Quẹt thẻ, bấm ✅ Lần này | OLED sang nhập PIN (nếu có) rồi quét mặt, mở cửa. Quẹt lần sau lại phải duyệt |
| 4.1d | Ngoài lịch, **duyệt 2 giờ / cả ngày** | Quẹt thẻ, bấm ✅ 2 giờ (hoặc ✅ Cả ngày) | Như trên; Tổng quan hiện "Đang được cho vào ngoài lịch". Quẹt lại trong thời hạn: vào thẳng PIN / quét mặt, không hỏi duyệt. Bấm Thu hồi thì lại phải duyệt |
| 4.2 | Thẻ lạ | `uid 12345678` (hoặc quẹt thẻ chưa đăng ký) | Từ chối, ghi Nhật ký thẻ không tồn tại |
| 4.3 | Thẻ hết hạn | Đặt `expires_at` trong quá khứ cho một thẻ rồi quẹt | Từ chối thẻ hết hạn |
| 4.4 | Tài khoản bị đình chỉ | Web → đình chỉ SV, quẹt thẻ | Từ chối, hiện lý do đình chỉ |
| 4.5 | Thẻ đã thu hồi | Web → thu hồi thẻ SV C, quẹt lại | Từ chối `card_revoked`, **cảnh báo mức Cao** `revoked_card_used` |

## Cấp 5: Tấn công dò mã và khóa thẻ

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 5.1 | Sai PIN 3 lần trong 1 phiên | Quẹt thẻ A, nhập sai 3 lần | Lần 3: phiên đóng, OLED báo từ chối; Nhật ký 3 dòng `pin_wrong`; cảnh báo `pin_wrong` (Trung bình). Thẻ **chưa** bị khóa |
| 5.2 | Đủ 5 lần sai trong 10 phút | Quẹt lại thẻ A, sai thêm 2 lần | Thẻ **khóa tạm 5 phút**, cảnh báo `card_locked`; thiết bị vào LOCKOUT 15 giây |
| 5.3 | Quẹt khi đang bị khóa | Quẹt thẻ A | Từ chối `card_locked`, OLED báo còn khoảng bao nhiêu phút |
| 5.4 | PIN đúng khi đang khóa | Thử thẻ A với PIN đúng | Vẫn bị từ chối (khóa áp dụng cho cả thẻ) |
| 5.5 | Khóa bậc 2 | Chờ hết 5 phút, lặp lại 5.1–5.2 | Lần này khóa **15 phút** (bậc 2) |
| 5.6 | Mở khóa thủ công | Web → Người dùng → thẻ → Mở khóa | Thẻ dùng lại được ngay; bộ đếm sai đếm lại từ đầu |
| 5.7 | Mặt sai nhiều lần | Lặp lại ca 3.5 nhiều lần liên tiếp | Số lần sai tính vào ngưỡng khóa thẻ như PIN |

## Cấp 6: Cảm biến cửa (cạy cửa, mở quá lâu)

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 6.1 | Cạy cửa | Cửa đóng, relay khóa, **không quẹt thẻ**; kéo cửa mở và giữ | Sau tối đa ~5 giây: cảnh báo **Cao** `door_forced` (chuông Web, Telegram nếu có cấu hình) |
| 6.2 | Không báo lặp | Giữ cửa mở tiếp | Không quá 1 cảnh báo mỗi 60 giây |
| 6.3 | Mở hợp lệ không bị báo nhầm | Mở cửa ngay sau khi vừa mở khóa bằng thẻ | **Không** có `door_forced` |
| 6.4 | Cửa mở quá lâu | Mở khóa hợp lệ, mở cửa và giữ quá 30 giây | Cảnh báo `door_held_open` (Trung bình), mỗi lần mở chỉ 1 cảnh báo; đóng cửa thì ghi `door_closed` |
| 6.5 | Cảm biến lỗi dây | Rút dây cảm biến | Cửa luôn hiện "mở" → phải thấy `door_held_open` (xác nhận lỗi dây gây báo động giả, cần kiểm tra trước khi bàn giao) |

## Cấp 7: Lỗi hệ thống và mạng (xấu nhất)

| # | Ca | Thao tác | Kỳ vọng |
|---|---|---|---|
| 7.1 | AI tắt | Tắt AI, quẹt thẻ + PIN đúng | Từ chối `ai_unavailable`, **không mở cửa**; ghi Nhật ký, cảnh báo AI không khả dụng |
| 7.2 | Backend tắt | Dừng uvicorn, quẹt thẻ | OLED báo lỗi mạng, **không mở khóa**; về chờ thẻ |
| 7.3 | Backend bật lại | Chạy lại uvicorn | Thiết bị tự online sau vài heartbeat, dùng lại bình thường |
| 7.4 | Mất Wi-Fi | Tắt router/hotspot | Serial báo mất Wi-Fi, không mở khóa; có Wi-Fi lại thì tự kết nối lại |
| 7.5 | Thiết bị mất liên lạc | Rút nguồn board | Web báo thiết bị **offline** sau khoảng vài chục giây, có cảnh báo/thông báo thiết bị |
| 7.6 | Token sai | Sửa `DEVICE_TOKEN` trên board rồi nạp | Backend trả 401, cửa không mở, không có dữ liệu giả vào Nhật ký |
| 7.7 | Mất điện giữa phiên | Rút nguồn lúc đang nhập PIN rồi cắm lại | Không mở cửa; phiên cũ hết hạn, quẹt lại bình thường |
| 7.8 | Quẹt liên tục | Quẹt thẻ nhiều lần rất nhanh | Không bị trùng phiên, không treo; Backend giới hạn tần suất |
| 7.9 | Camera board lỗi | Rút/che nguồn camera khi đang quét mặt | Hết 30 giây từ chối, không mở cửa, ghi `timeout` |
| 7.10 | Relay kẹt | Giữ relay đóng quá thời gian (kiểm tra bằng `status`) | Firmware tự nhả sau 8 giây; nếu không, kiểm tra relay và nguồn |

## Kết thúc mỗi ca

1. Chụp Nhật ký và Cảnh báo (ảnh bằng chứng cho báo cáo).
2. Mở khóa thẻ nếu bị khóa (ca 5.6) và đóng các cảnh báo đã xử lý (nút Xử lý).
3. Đặt lại cửa đóng, relay tắt (`status`).

## Tiêu chí nghiệm thu

- Ca nào có nhãn **không mở cửa** mà cửa mở: **lỗi nghiêm trọng**, dừng kiểm thử và sửa ngay.
- Mọi ca từ chối phải có dòng trong Nhật ký (lý do đúng) và, nếu quy định là cảnh báo, có cảnh báo tương ứng.
- Ca hạnh phúc (cấp 2) phải **không phát sinh cảnh báo**.
- Cấp 7: hệ thống luôn **fail-closed** (lỗi thì khóa, không mở).

> Ghi chú: tên lệnh Serial, câu chữ OLED và các tên cảnh báo ở trên lấy từ firmware và Backend hiện tại. Nếu OLED hiển thị khác chút (ví dụ không dấu), vẫn tính là đạt.
