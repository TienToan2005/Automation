# Kịch bản thuyết trình demo – Đề tài 9 (Kiểm soát ra vào phòng lab)

Mỗi nhóm trình bày khoảng **8–10 phút** (6 phút nói + demo, 2–3 phút hỏi đáp). Cả hai nhóm dùng chung một hệ thống thật, nên **nên thống nhất ai bật hệ thống trước** để không giành cổng 8080 và 5050.

## Chuẩn bị chung (làm trước giờ trình bày 15 phút)

1. Bật backend: `docker compose up -d backend`, mở `http://localhost:8080` và đăng nhập.
2. Bật AI nhận diện mặt: `.\start_ai.ps1 -Camera "http://192.168.1.195:81/stream"`.
3. Cắm nguồn ESP32-S3, xem OLED báo đã nối WiFi (nếu chưa: gõ `status` trong Serial Monitor, COM6).
4. Mở sẵn 4 tab: **Tổng quan**, **Nhật ký ra vào**, **Cảnh báo**, **Người dùng** (`/users/3`).
5. Mở Telegram trên điện thoại để chiếu lên màn hình (chỉ nhận cảnh báo mức cao).
6. Mở sẵn file báo cáo và ảnh sơ đồ luồng (Hình 3) để quay lại khi cần.
7. **Phương án dự phòng:** nếu mạch hoặc camera lỗi, chạy lại kịch bản bằng các lệnh API trong `docs/HUONG_DAN_KIEM_THU.md` và nói rõ đây là mô phỏng; mở sẵn ảnh chụp kết quả trong `docs/anh_bao_cao/`.

> Lưu ý hiện tại: cảm biến cửa MC-38 (GPIO2) cần nối vào GND, nếu chưa nối thì cảm biến luôn báo "mở". Nhóm 9.2 kiểm tra trước, nhóm 9.1 không bị ảnh hưởng.

---

# Nhóm 9.1 – Xác thực và phân quyền

**Người trình bày:** Đoàn Quốc Anh (phần backend, luồng xác thực), Trần Ngọc Thiện (phần mạch, demo, Web).

## Thông điệp chính (nói trong 30 giây đầu)
"Ra vào phòng lab phải qua **ba lớp**: thẻ RFID, mã PIN và khuôn mặt. Quyền ra vào còn bị giới hạn theo **lịch riêng từng người**. Thiếu một lớp, cửa không mở."

## Cấu trúc 8–10 phút

| Phút | Nội dung | Người nói | Màn hình |
|---|---|---|---|
| 0:00–0:45 | Bài toán và mục tiêu: vì sao chỉ thẻ thì chưa đủ | Anh | Slide tiêu đề |
| 0:45–2:00 | Kiến trúc: ESP32-S3 (RC522, bàn phím PCF8574, OLED, relay) → Backend FastAPI → AI nhận diện mặt | Anh | Sơ đồ khối + Hình 3 (luồng) |
| 2:00–3:00 | Luồng xác thực: quẹt thẻ → kiểm tra lịch → PIN (30 s) → khuôn mặt (30 s) → mở khóa | Anh | Hình 3 |
| 3:00–7:00 | **Demo trực tiếp** (4 tình huống bên dưới) | Thiện | Mạch thật + Web |
| 7:00–8:00 | Bảo mật: PIN băm, giới hạn sai, khóa tạm thẻ | Anh | Bảng ngưỡng |
| 8:00–9:00 | Kết luận, hạn chế, hướng phát triển | Thiện | Slide cuối |

## Demo 4 tình huống (đi từ đúng đến sai)

**Tình huống 1 – Hợp lệ (mở cửa thành công)**
- Làm: quẹt thẻ đúng → nhập PIN đúng → nhìn camera.
- Nói: "OLED lần lượt báo nhập PIN, quét mặt, rồi relay đóng và cửa mở."
- Chỉ trên Web: **Nhật ký ra vào** có dòng thành công, đủ thẻ, PIN và khuôn mặt.

**Tình huống 2 – Sai PIN**
- Làm: quẹt thẻ đúng, nhập PIN sai.
- Nói: "Mỗi phiên cho sai tối đa **3 lần**. Sai 5 lần trong 10 phút thì thẻ bị khóa 5 phút; lần sau khóa 15 rồi 30 phút."
- Chỉ trên Web: cảnh báo `pin_wrong` (mức Trung bình), thấy trong chuông Web.

**Tình huống 3 – Ngoài lịch**
- Làm: dùng thẻ của người có lịch không gồm ngày hôm nay (ví dụ không cho Chủ nhật).
- Nói: "Lịch được kiểm tra **ngay lúc quẹt thẻ**, trước cả bước PIN, nên người ngoài lịch không biết được PIN có đúng hay không."
- Chỉ trên Web: trang `/users/3` hiện lịch; nhật ký ghi `outside_schedule`.

**Tình huống 4 – Thẻ đã thu hồi**
- Làm: thu hồi thẻ trên Web, rồi quẹt lại.
- Nói: "Thẻ bị thu hồi bị từ chối ngay và tạo cảnh báo mức **Cao**."
- Chỉ trên Web: cảnh báo `revoked_card_used`; Telegram nhận tin (vì mức Cao).

## Câu hỏi dễ gặp
- **Vì sao kiểm tra lịch trước PIN?** Để không tiết lộ thông tin PIN cho người không có quyền vào lúc đó.
- **PIN lưu thế nào?** Chỉ lưu bản băm ở backend, không lưu PIN gốc.
- **Chống ảnh chụp giả mặt?** AI có kiểm tra giả mạo (`spoof_pad`), phát hiện thì báo mức Cao.
- **Mất kết nối backend thì sao?** Thiết bị không tự mở cửa; cửa vẫn mở được bằng nút thoát phía trong (GPIO47).
- **Hạn chế?** Chưa có còi tại chỗ; cảm biến cửa phụ thuộc đấu dây.

---

# Nhóm 9.2 – Phát hiện truy cập trái phép và cảnh báo bất thường

**Người trình bày:** Hoàng Minh Song (phần mạch, cảm biến cửa, Wokwi), Hoàng Tiến Toàn (phần backend, quy tắc phát hiện, cảnh báo).

## Thông điệp chính (30 giây đầu)
"Hệ thống không chỉ cho phép hay từ chối. Nó **nhận ra hành vi bất thường** như dò mã, dùng thẻ đã thu hồi, cạy cửa, để cửa mở quá lâu, rồi báo ngay cho người quản lý."

## Cấu trúc 8–10 phút

| Phút | Nội dung | Người nói | Màn hình |
|---|---|---|---|
| 0:00–0:45 | Bài toán: lab bị dò mã, cạy cửa mà không ai biết | Toàn | Slide tiêu đề |
| 0:45–2:00 | Kiến trúc: cảm biến cửa MC-38 + relay + backend + 3 kênh cảnh báo (OLED, chuông Web, Telegram) | Song | Sơ đồ khối + Wokwi |
| 2:00–3:00 | Các quy tắc phát hiện và mức cảnh báo | Toàn | Bảng quy tắc (bên dưới) |
| 3:00–7:30 | **Demo trực tiếp** (4 tình huống) | Song + Toàn | Mạch thật + Web + Telegram |
| 7:30–8:30 | Nguyên tắc: nhật ký ghi đủ, Telegram chỉ báo việc nguy hiểm | Toàn | Slide |
| 8:30–9:30 | Kết luận, hạn chế, hướng phát triển | Song | Slide cuối |

## Bảng quy tắc (dùng ở phút 2:00)

| Sự kiện | Tên cảnh báo | Mức | Điều kiện |
|---|---|---|---|
| Sai PIN nhiều lần | `pin_wrong` | Trung bình | 3 lần sai/phiên; 5 lần/10 phút thì khóa thẻ |
| Thẻ bị khóa tạm | `card_locked` | Trung bình | Khóa 5, 15, 30 phút |
| Quẹt ngoài lịch | `outside_schedule` | Trung bình | Lịch của người dùng |
| Dùng thẻ đã thu hồi | `revoked_card_used` | Cao | Ngay lập tức |
| Giả mạo khuôn mặt | `spoof_pad` | Cao | 3 lần/15 phút |
| Cạy cửa | `door_forced` | Cao | Cửa mở khi relay đang khóa quá 5 giây |
| Cửa mở quá lâu | `door_held_open` | Trung bình | Mở quá 30 giây |
| Thiết bị mất kết nối | offline | Trung bình | Quá 10 giây không heartbeat |

## Demo 4 tình huống

**Tình huống 1 – Truy cập bình thường (không có cảnh báo)**
- Làm: quẹt thẻ, PIN, mặt đúng, vào và đóng cửa.
- Nói: "Truy cập đúng thì chỉ có nhật ký, **không phát sinh cảnh báo**, để người quản lý không bị làm phiền."

**Tình huống 2 – Dò mã PIN**
- Làm: quẹt thẻ, cố ý nhập sai PIN 3 lần, lặp lại để đủ 5 lần.
- Nói: "Hệ thống thấy sai liên tiếp nên cảnh báo, rồi **khóa tạm thẻ 5 phút**."
- Chỉ: cảnh báo `pin_wrong` rồi `card_locked` trên chuông Web.

**Tình huống 3 – Cạy cửa (cảnh báo Cao)**
- Làm: khi relay đang khóa, mở cửa bằng tay (hoặc nhả cảm biến MC-38).
- Nói: "Cảm biến báo cửa mở trong khi **không có lệnh mở khóa**, hệ thống kết luận có cạy cửa."
- Chỉ: cảnh báo `door_forced`; **điện thoại nhận tin Telegram** vì là mức Cao.

**Tình huống 4 – Cửa mở quá lâu**
- Làm: mở cửa hợp lệ rồi để mở quá 30 giây.
- Nói: "Cảnh báo mức Trung bình. Nó vào **Nhật ký và chuông Web**, nhưng **không gửi Telegram**, vì Telegram chỉ dành cho việc nguy hiểm."
- Chỉ: nhật ký có dòng `door_held_open`, Telegram không có tin mới.

> Nếu cảm biến chưa nối chắc để diễn tình huống 3 và 4, dùng mạch **Wokwi** (`diagram.json`) hoặc chạy lệnh API mô phỏng heartbeat có trạng thái cửa, và nói rõ đây là mô phỏng.

## Câu hỏi dễ gặp
- **Vì sao Telegram chỉ báo mức Cao?** Tránh quá tải cảnh báo; nhật ký và chuông Web vẫn ghi đủ mọi sự kiện.
- **Sao không có còi?** Phần cứng hiện chưa gắn; cảnh báo tại chỗ dùng OLED, từ xa dùng Web và Telegram. Đây là hướng phát triển.
- **Cảnh báo có bị lặp liên tục không?** Có giới hạn: cạy cửa chờ 60 giây giữa hai lần báo, Telegram giới hạn 30 giây.
- **Làm sao biết "cạy cửa" mà không phải mở bình thường?** So sánh trạng thái relay với cảm biến cửa, có ân hạn 5 giây sau lệnh mở khóa.
- **Các thông số có đổi được không?** Có, cấu hình trong backend (`config.py`).

---

## Mẹo chung cho cả hai nhóm
- Tập demo ít nhất 2 lần với đúng thiết bị trước giờ trình bày.
- Mỗi tình huống nói theo mẫu: **làm gì, hệ thống phản ứng thế nào, bằng chứng trên Web**.
- Người không nói thì giữ thiết bị và thao tác, người nói không cầm chuột.
- Đừng để lộ mật khẩu WiFi, token hay mã bot Telegram trên màn hình chiếu.
