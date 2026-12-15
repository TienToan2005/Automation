import base64
import uuid

from app.services import ai_client

from .conftest import DEVICE, SERVICE, guide_payload


def scan(client, uid="A123"):
    return client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": uid}, headers=DEVICE)


def verify(client, session_id, **kw):
    ev = {"camera_id": "cam1", "student_id": "B23DCAT286", "confidence_score": 0.89, "session_id": session_id,
          "result": "granted", "reason": "ok",
          "liveness": {"passed": True, "pad_score": 0.95, "challenge_type": "blink"}, "duration_ms": 4000, **kw}
    return client.post("/api/v1/access/verify", json=ev, headers=SERVICE)


def heartbeat(client, **kw):
    body = {"device_id": "door-esp32-01", "state": "WAIT_CARD", "relay": 0, "rssi": -60, "uptime_s": 5, "ip": "10.0.0.2", **kw}
    return client.post("/api/v1/device/heartbeat", json=body, headers=DEVICE)


# ------------------------------ Đăng nhập / phân quyền ------------------------------
def test_pages_redirect_to_login_when_anonymous(client):
    assert client.get("/", follow_redirects=False).status_code == 303
    assert client.get("/login").status_code == 200


def test_login_wrong_password(client):
    r = client.post("/api/v1/auth/login", json={"student_id": "admin", "password": "sai"})
    assert r.status_code == 401


def test_admin_pages_render(admin, student):
    for path in ("/dashboard", "/users", f"/users/{student}", "/logs", "/alerts", "/openapi.json"):
        assert admin.get(path).status_code == 200, path


def test_student_has_no_admin_rights(client, student):
    client.post("/api/v1/auth/logout")
    assert client.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"}).status_code == 200
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/v1/alerts").status_code == 403
    assert client.get("/api/v1/devices").status_code == 403
    assert client.get("/api/v1/system/status").status_code == 403
    assert client.post("/api/v1/door/emergency-open", json={"reason": "muốn vào phòng"}).status_code == 403
    assert client.get("/dashboard").status_code == 403
    assert client.get("/me").status_code == 200
    assert client.get("/api/v1/users/1").status_code == 403           # hồ sơ admin


def test_student_sees_only_own_logs_and_enrolls_own_face(client, student):
    scan(client)    # tạo log cho SV
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    logs = client.get("/api/v1/access-logs").json()
    assert logs["total"] > 0 and all(l["student_id"] == "B23DCAT286" for l in logs["items"])
    imgs = [("images", (f"{i}.jpg", b"ok")) for i in range(3)]
    assert client.put(f"/api/v1/users/{student}/face", files=imgs).status_code == 200
    assert client.put("/api/v1/users/1/face", files=imgs).status_code == 403


def test_suspended_account_cannot_login_or_use_token(admin, student):
    admin.post(f"/api/v1/users/{student}/suspend", json={"reason": "test"})
    admin.post("/api/v1/auth/logout")
    r = admin.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert r.status_code == 403


# ------------------------------ Đăng ký mặt ------------------------------
def test_face_enroll_needs_enough_valid_images(admin):
    uid = admin.post("/api/v1/users", json={"student_id": "S2", "full_name": "B", "password": "123456"}).json()["id"]
    r = admin.put(f"/api/v1/users/{uid}/face", files=[("images", ("a.jpg", b"bad")), ("images", ("b.jpg", b"ok"))])
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["reason"] == "no_face"


# ------------------------------ Luồng quẹt thẻ -> AI -> mở cửa ------------------------------
def test_full_access_flow(admin, student, fake_ai):
    assert scan(admin, "A123").status_code == 202          # (không cần đăng nhập, dùng device token)
    r = scan(admin)
    body = r.json()
    assert r.status_code == 202 and body["action"] == "scan_face"
    sid = body["data"]["session_id"]
    assert fake_ai["trigger"][-1] == ("B23DCAT286", sid, 512)

    # Đang chờ: lấy gợi ý OLED từ AI
    fake_ai["status"] = {"session_id": sid, "hint": "move_closer", "challenge": {"type": "blink", "text": "HAY CHOP MAT"}, "time_left": 9}
    st = admin.get(f"/api/v1/access/session/{sid}", headers=DEVICE).json()
    assert st == {"status": "pending", "reason": "", "hint": "move_closer", "challenge_type": "blink",
                  "challenge_text": "HAY CHOP MAT", "time_left": 9, "approval": ""}

    # AI báo granted
    r = verify(admin, sid)
    assert r.status_code == 200 and r.json()["action"] == "open_door"
    assert admin.get(f"/api/v1/access/session/{sid}", headers=DEVICE).json()["status"] == "granted"

    # Gửi lại cùng phiên không ghi trùng
    verify(admin, sid)
    assert admin.get(f"/api/v1/access-logs?event=face_verify&student_id=B23DCAT286").json()["total"] == 2
    own = [l for l in admin.get("/api/v1/access-logs?event=face_verify").json()["items"] if l["session_id"] == sid]
    assert len(own) == 1, "gửi lại cùng phiên không ghi trùng"
    # lần quẹt thẻ đầu bị lần quẹt thứ hai thay thế: phiên đó được đóng và ghi nhật ký, không treo vô thời hạn
    assert [l["reason"] for l in admin.get("/api/v1/access-logs?event=face_verify").json()["items"] if l["session_id"] != sid] == ["superseded"]


def test_card_scan_requires_device_token(client, student):
    assert client.post("/api/v1/access/card-scan", json={"device_id": "d", "uid": "A123"}).status_code == 401


def test_card_scan_denials(admin, student):
    assert scan(admin, "ZZZZ").json()["data"]["reason"] == "unknown_card"

    admin.post(f"/api/v1/users/{student}/suspend", json={"reason": "x"})
    assert scan(admin).json()["data"]["reason"] == "account_suspended"
    admin.post(f"/api/v1/users/{student}/activate")

    admin.delete(f"/api/v1/users/{student}/face")
    assert scan(admin).json()["data"]["reason"] == "not_enrolled"


def test_ai_unavailable_denies(admin, student, monkeypatch):
    def boom(*a):
        raise ai_client.AIUnavailable("down")
    from app.services import ai_client
    monkeypatch.setattr(ai_client, "trigger", boom)
    r = scan(admin)
    assert r.status_code == 403 and r.json()["data"]["reason"] == "ai_unavailable"


def test_revoked_card_raises_alert(admin, student):
    card_id = admin.get(f"/api/v1/users/{student}").json()["cards"][0]["id"]
    admin.post(f"/api/v1/cards/{card_id}/revoke")
    assert scan(admin).json()["data"]["reason"] == "card_revoked"
    assert any(a["reason"] == "revoked_card_used" for a in admin.get("/api/v1/alerts").json())


def test_spoof_creates_alert_with_snapshot(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    r = verify(admin, sid, result="denied", reason="spoof_pad",
               snapshot_jpeg_base64=base64.b64encode(b"jpegdata").decode())
    assert r.json()["action"] == "none"
    alerts = admin.get("/api/v1/alerts").json()
    assert alerts[0]["level"] == "high" and alerts[0]["snapshot_url"]
    assert admin.get(alerts[0]["snapshot_url"]).content == b"jpegdata"
    assert admin.get("/api/v1/snapshots/..%2F..%2Fapp%2Fmain.py").status_code == 404


def test_granted_is_denied_if_account_suspended_mid_scan(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    admin.post(f"/api/v1/users/{student}/suspend", json={"reason": "x"})
    r = verify(admin, sid)
    assert r.status_code == 403 and r.json()["action"] == "none"


def test_cancel_session_calls_ai(admin, student, fake_ai):
    sid = scan(admin).json()["data"]["session_id"]
    assert admin.post(f"/api/v1/access/session/{sid}/cancel", headers=DEVICE).status_code == 200
    assert fake_ai["cancel"] == 1


def test_unknown_session_404(admin):
    assert admin.get("/api/v1/access/session/nope", headers=DEVICE).status_code == 404


# ------------------------------ Điều khiển thiết bị từ web ------------------------------
def test_device_heartbeat_and_status(admin):
    assert admin.post("/api/v1/device/heartbeat", json={"device_id": "x"}).status_code == 401
    assert heartbeat(admin, state="WAIT_FACE", relay=1).json() == {"commands": []}
    dev = admin.get("/api/v1/devices").json()[0]
    assert dev["online"] and dev["state"] == "WAIT_FACE" and dev["relay"] == 1 and dev["rssi"] == -60


def test_remote_open_reaches_device_once(admin):
    heartbeat(admin)
    assert admin.post("/api/v1/door/emergency-open", json={"reason": "ab"}).status_code == 400   # lý do quá ngắn
    r = admin.post("/api/v1/door/emergency-open", json={"reason": "Quên thẻ, cần lấy thiết bị"})
    assert r.status_code == 200
    cmds = heartbeat(admin).json()["commands"]
    assert cmds == [{"command": "open_lock", "duration_ms": 5000, "reason": "Quên thẻ, cần lấy thiết bị"}]
    assert heartbeat(admin).json()["commands"] == []                       # lệnh chỉ giao một lần
    logs = admin.get("/api/v1/access-logs?event=remote_open").json()
    assert logs["total"] == 1 and logs["items"][0]["note"].startswith("Quên thẻ")


def test_remote_command_fails_when_device_offline(admin):
    r = admin.post("/api/v1/door/emergency-open", json={"reason": "Cần mở cửa gấp"})
    assert r.status_code == 409
    assert admin.get("/api/v1/access-logs?event=remote_open").json()["total"] == 0


def test_reset_lockout_command(admin):
    heartbeat(admin, state="LOCKOUT")
    admin.post("/api/v1/devices/door-esp32-01/commands", json={"command": "reset_lockout"})
    assert heartbeat(admin).json()["commands"][0]["command"] == "reset_lockout"


def test_exit_button_logged(admin):
    admin.post("/api/v1/access/exit", json={"device_id": "door-esp32-01"}, headers=DEVICE)
    assert admin.get("/api/v1/access-logs?event=exit_button").json()["total"] == 1


def test_create_user_with_live_face(admin):
    form = {"student_id": "B23X1", "full_name": "SV Mới", "password": "123456", "role": "student", "card_uid": "ab12"}
    r = admin.post("/api/v1/users/enroll", data=form, files=[("images", (f"{i}.jpg", b"ok")) for i in range(3)])
    assert r.status_code == 201, r.text
    u = r.json()["user"]
    assert u["has_face"] and u["cards"][0]["uid"] == "AB12" and r.json()["used_images"] == 3


def test_live_enroll_rejects_bad_frames_without_creating_user(admin):
    form = {"student_id": "B23X2", "full_name": "SV Lỗi", "password": "123456"}
    imgs = [("images", ("a.jpg", b"bad")), ("images", ("b.jpg", b"ok")), ("images", ("c.jpg", b"ok"))]
    r = admin.post("/api/v1/users/enroll", data=form, files=imgs)
    assert r.status_code == 422 and r.json()["detail"]["errors"][0]["reason"] == "no_face"
    assert all(u["student_id"] != "B23X2" for u in admin.get("/api/v1/users").json())
    dup = admin.post("/api/v1/users/enroll", data={**form, "student_id": "admin"}, files=imgs)
    assert dup.status_code == 409


def test_face_scan_preview(admin):
    ok = admin.post("/api/v1/face/scan", files={"image": ("f.jpg", b"ok")}).json()
    bad = admin.post("/api/v1/face/scan", files={"image": ("f.jpg", b"bad")}).json()
    assert ok["ok"] and "embedding" not in ok
    assert not bad["ok"] and bad["message"] == "Không thấy khuôn mặt"


# ------------------------------ Quét mặt có hướng dẫn (nhìn thẳng -> trái -> phải -> chớp mắt) ------------------------------
def guide_frame(client, **form):
    return client.post("/api/v1/face/guide/frame", data={"session_id": "S1", **form}, files={"image": ("f.jpg", b"frame-bytes")})


def test_guide_start_adds_vietnamese_labels_and_the_first_instruction(admin):
    body = admin.post("/api/v1/face/guide/start").json()
    assert body["session_id"] == "S1" and body["step"] == "front"
    assert [s["label"] for s in body["steps"]] == ["Nhìn thẳng", "Quay trái", "Quay phải", "Chớp mắt"]
    assert body["instruction"] == "Nhìn thẳng vào camera"


def test_guide_frame_forwards_the_image_and_explains_the_hint_for_the_current_step(admin, fake_ai):
    fake_ai["guide_reply"] = guide_payload(step="left", index=1, hint="wrong_way", passed_step="front")
    body = guide_frame(admin).json()
    assert fake_ai["guide"] == [("S1", b"frame-bytes", None)]
    assert body["instruction"] == "Quay đầu sang trái" and body["message"] == "Quay sang bên kia"
    assert body["passed_step"] == "front"                                     # AI quyết định, backend không đổi


def test_guide_frame_without_a_hint_has_an_empty_message(admin):
    assert guide_frame(admin).json()["message"] == ""


def test_guide_unknown_hint_code_is_shown_as_is_rather_than_hidden(admin, fake_ai):
    fake_ai["guide_reply"] = guide_payload(hint="new_code_from_a_newer_ai")
    assert guide_frame(admin).json()["message"] == "new_code_from_a_newer_ai"


def test_guide_command_can_be_sent_without_an_image(admin, fake_ai):
    admin.post("/api/v1/face/guide/frame", data={"session_id": "S1", "command": "retry"})
    assert fake_ai["guide"] == [("S1", None, "retry")]


def test_guide_finished_session_has_no_step_and_says_so(admin, fake_ai):
    fake_ai["guide_reply"] = guide_payload(step=None, index=4, done=True, passed_step="blink")
    body = guide_frame(admin).json()
    assert body["done"] is True and body["step"] is None and body["instruction"] == "Hoàn tất quét khuôn mặt"


def test_guide_rejects_oversized_frames_without_calling_the_ai(admin, fake_ai):
    r = admin.post("/api/v1/face/guide/frame", data={"session_id": "S1"},
                   files={"image": ("f.jpg", b"x" * (8 * 1024 * 1024 + 1))})
    assert r.status_code == 413 and fake_ai["guide"] == []


def test_guide_is_admin_only(client, student):
    client.post("/api/v1/auth/logout")
    assert client.post("/api/v1/face/guide/start").status_code == 401
    assert guide_frame(client).status_code == 401
    client.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert client.post("/api/v1/face/guide/start").status_code == 403
    assert guide_frame(client).status_code == 403


def test_guide_when_the_ai_is_down_is_503_with_a_code_the_page_can_react_to(admin, monkeypatch):
    def down(*args, **kwargs):
        raise ai_client.AIUnavailable("connection refused")
    monkeypatch.setattr(ai_client, "enroll_start", down)
    monkeypatch.setattr(ai_client, "enroll_frame", down)
    for r in (admin.post("/api/v1/face/guide/start"), guide_frame(admin)):
        assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_unavailable"


def test_guide_expired_session_is_410_so_the_page_can_restart(admin, monkeypatch):
    def gone(*args, **kwargs):
        raise ai_client.AISessionExpired()
    monkeypatch.setattr(ai_client, "enroll_frame", gone)
    r = guide_frame(admin)
    assert r.status_code == 410 and r.json()["detail"]["code"] == "session_expired"


def test_guide_command_the_ai_refuses_is_400(admin, monkeypatch):
    def refuse(*args, **kwargs):
        raise ai_client.AIRejected("Only the blink step can be skipped")
    monkeypatch.setattr(ai_client, "enroll_frame", refuse)
    assert guide_frame(admin, command="skip").status_code == 400
