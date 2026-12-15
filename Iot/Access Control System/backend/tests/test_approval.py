"""Quẹt thẻ NGOÀI LỊCH: không từ chối ngay mà chờ admin duyệt (Web hoặc nút bấm Telegram) trong approval_timeout_s giây.

Được duyệt thì phiên đi tiếp như bình thường (PIN nếu có, rồi khuôn mặt); bị từ chối hoặc hết giờ thì kết thúc, không tính
vào khóa tạm thẻ. Quyền duyệt chỉ thuộc admin đăng nhập hoặc đúng cuộc trò chuyện Telegram đã cấu hình."""
from datetime import datetime, timedelta

import pytest

from app.core.clock import utcnow
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AccessLog, AccessSchedule, Alert, AuthSession, Card
from app.services import notifier as notifier_module
from app.services import schedule_service, telegram_bot
from app.services.notifier import notifier

DEV = {"X-Device-Token": "dev-device-token"}
SVC = {"X-Service-Token": "dev-service-token"}
MON_1900 = datetime(2026, 12, 7, 12, 0)          # 19:00 giờ VN, ngoài khung 08:00-17:00


@pytest.fixture(autouse=True)
def outside_hours(monkeypatch, client):
    monkeypatch.setattr(schedule_service, "now_utc", lambda: MON_1900)
    with SessionLocal() as db:
        db.add(AccessSchedule(weekdays="0,1,2,3,4", start_time="08:00", end_time="17:00"))
        db.commit()


@pytest.fixture()
def with_pin(admin, student):
    assert admin.post(f"/api/v1/users/{student}/pin", json={"pin": "2468"}).status_code == 200
    return student


def scan(client, uid="a123"):
    return client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": uid}, headers=DEV)


def status(client, sid):
    return client.get(f"/api/v1/access/session/{sid}", headers=DEV).json()


def decide(client, sid, what):
    return client.post(f"/api/v1/access/approvals/{sid}/{what}")


def verify(client, sid, result="granted", reason="ok"):
    return client.post("/api/v1/access/verify", headers=SVC, json={
        "session_id": sid, "student_id": "B23DCAT286", "camera_id": "cam", "result": result, "reason": reason,
        "confidence_score": 0.7, "liveness": {"pad_score": 0.9, "challenge_type": "blink", "passed": True}})


def expire(sid):
    with SessionLocal() as db:
        s = db.query(AuthSession).filter(AuthSession.session_id == sid).one()
        s.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()


# ---------- quẹt ngoài lịch -> chờ duyệt ----------
def test_outside_schedule_waits_for_approval_instead_of_denying(admin, student, fake_ai):
    r = scan(admin)
    body = r.json()
    assert r.status_code == 202 and body["action"] == "await_approval"
    assert body["data"]["approval_timeout_s"] == settings.approval_timeout_s == 120
    assert fake_ai["trigger"] == []                                    # chưa bật camera khi chưa được duyệt
    st = status(admin, body["data"]["session_id"])
    assert st["status"] == "pending" and st["approval"] == "pending" and st["hint"] == "await_approval"
    assert 0 < st["time_left"] <= 120


def test_pending_requests_are_listed_for_admin_only(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    rows = admin.get("/api/v1/access/approvals").json()
    assert [r["session_id"] for r in rows] == [sid]
    assert rows[0]["student_id"] == "B23DCAT286" and rows[0]["seconds_left"] > 0
    admin.post("/api/v1/auth/logout")
    assert admin.get("/api/v1/access/approvals").status_code == 401
    admin.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert admin.get("/api/v1/access/approvals").status_code == 403
    assert decide(admin, sid, "approve").status_code == 403


def test_device_token_cannot_approve(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    admin.post("/api/v1/auth/logout")
    assert admin.post(f"/api/v1/access/approvals/{sid}/approve", headers=DEV).status_code == 401


# ---------- được duyệt ----------
def test_approved_user_without_pin_goes_to_face_and_can_be_granted(admin, student, fake_ai):
    sid = scan(admin).json()["data"]["session_id"]
    r = decide(admin, sid, "approve")
    assert r.status_code == 200
    assert len(fake_ai["trigger"]) == 1                                 # lúc này mới bật camera
    st = status(admin, sid)
    assert st["status"] == "pending" and st["approval"] == "approved"
    r = verify(admin, sid)
    assert r.status_code == 200 and r.json()["action"] == "open_door"   # đã duyệt thì KHÔNG bị chặn lại vì ngoài lịch
    assert status(admin, sid)["status"] == "granted"
    with SessionLocal() as db:
        note = " ".join(l.note for l in db.query(AccessLog).filter(AccessLog.reason == "approval_granted"))
        assert "admin" in note


def test_approved_user_with_pin_must_still_enter_pin(admin, with_pin, fake_ai):
    sid = scan(admin).json()["data"]["session_id"]
    decide(admin, sid, "approve")
    assert fake_ai["trigger"] == []
    assert status(admin, sid)["hint"] == "enter_pin"
    bad = admin.post(f"/api/v1/access/session/{sid}/pin", json={"pin": "0000"}, headers=DEV)
    assert bad.status_code == 403
    ok = admin.post(f"/api/v1/access/session/{sid}/pin", json={"pin": "2468"}, headers=DEV)
    assert ok.status_code == 202 and ok.json()["action"] == "scan_face"
    assert verify(admin, sid).json()["action"] == "open_door"


def test_pin_cannot_be_entered_before_approval(admin, with_pin):
    sid = scan(admin).json()["data"]["session_id"]
    r = admin.post(f"/api/v1/access/session/{sid}/pin", json={"pin": "2468"}, headers=DEV)
    assert r.status_code == 409


def test_face_result_cannot_grant_a_session_that_was_never_approved(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    r = verify(admin, sid)
    assert r.json()["action"] != "open_door"
    assert status(admin, sid)["status"] == "pending"


# ---------- bị từ chối / hết giờ ----------
def test_rejected_request_ends_the_session_without_locking_the_card(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    assert decide(admin, sid, "reject").status_code == 200
    st = status(admin, sid)
    assert st["status"] == "denied" and st["reason"] == "approval_rejected"
    with SessionLocal() as db:
        card = db.query(Card).one()
        assert card.locked_until is None and card.lock_level == 0


def test_request_expires_after_the_timeout(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    expire(sid)
    st = status(admin, sid)
    assert st["status"] == "timeout" and st["reason"] == "approval_timeout"
    assert decide(admin, sid, "approve").status_code == 409             # duyệt muộn không còn tác dụng
    assert admin.get("/api/v1/access/approvals").json() == []


def test_a_decision_is_final(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    assert decide(admin, sid, "approve").status_code == 200
    assert decide(admin, sid, "reject").status_code == 409
    assert decide(admin, sid, "approve").status_code == 409


def test_unknown_session_is_404(admin, student):
    assert decide(admin, "nope", "approve").status_code == 404


def test_new_scan_replaces_the_waiting_request(admin, student):
    first = scan(admin).json()["data"]["session_id"]
    second = scan(admin).json()["data"]["session_id"]
    assert first != second
    assert [r["session_id"] for r in admin.get("/api/v1/access/approvals").json()] == [second]
    assert decide(admin, first, "approve").status_code == 409


def test_revoking_the_card_while_waiting_blocks_the_approval(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    with SessionLocal() as db:
        card = db.query(Card).one()
        card.status = "revoked"
        db.commit()
    assert decide(admin, sid, "approve").status_code == 409
    assert status(admin, sid)["status"] == "denied"


def test_in_schedule_scan_needs_no_approval(admin, student, monkeypatch):
    monkeypatch.setattr(schedule_service, "now_utc", lambda: datetime(2026, 12, 7, 2, 0))
    r = scan(admin)
    assert r.status_code == 202 and r.json()["action"] == "scan_face"


def test_cannot_ask_for_approval_without_a_face_template(admin):
    admin.post("/api/v1/users", json={"student_id": "B23DCAT999", "full_name": "SV B", "password": "123456", "card_uid": "b999"})
    r = scan(admin, "b999")
    assert r.status_code == 403 and r.json()["data"]["reason"] == "not_enrolled"


def test_one_outside_schedule_alert_until_resolved(admin, student):
    for _ in range(3):
        scan(admin)
    with SessionLocal() as db:
        assert db.query(Alert).filter(Alert.reason == "outside_schedule").count() == 1


# ---------- thông báo Telegram có nút bấm ----------
@pytest.fixture()
def tele(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "TOK")
    monkeypatch.setattr(settings, "telegram_chat_id", "555")
    sent = []

    def fake_post(url, **kw):
        sent.append((url.rsplit("/", 1)[-1], kw))

        class R:
            ok = True
            status_code = 200
            text = ""

            def json(self):
                return {"ok": True, "result": []}
        return R()

    monkeypatch.setattr(notifier_module.requests, "post", fake_post)
    monkeypatch.setattr(telegram_bot.requests, "post", fake_post)
    return sent


def test_every_request_goes_to_telegram_with_approve_and_reject_buttons(admin, student, tele):
    sid = scan(admin).json()["data"]["session_id"]
    notifier.flush()
    msgs = [kw for name, kw in tele if name == "sendMessage"]
    assert len(msgs) == 1
    assert "B23DCAT286" in msgs[0]["data"]["text"] and "2 phút" in msgs[0]["data"]["text"]
    import json
    kb = json.loads(msgs[0]["data"]["reply_markup"])["inline_keyboard"][0]
    assert [b["callback_data"] for b in kb] == [f"ap:{sid}:y", f"ap:{sid}:h2", f"ap:{sid}:d"]
    reject = json.loads(msgs[0]["data"]["reply_markup"])["inline_keyboard"][1]
    assert [b["callback_data"] for b in reject] == [f"ap:{sid}:n"]


def test_telegram_requests_ignore_the_min_level_and_the_cooldown(admin, student, tele, monkeypatch):
    monkeypatch.setattr(settings, "notify_min_level", "high")
    scan(admin)
    scan(admin)                                                         # cùng người, trong khoảng chống lặp: vẫn phải gửi
    notifier.flush()
    assert len([1 for name, _ in tele if name == "sendMessage"]) == 2


def _callback(sid, what, chat=555, user="ad"):
    return {"update_id": 1, "callback_query": {"id": "cb1", "from": {"id": 9, "username": user},
                                               "message": {"message_id": 7, "chat": {"id": chat}, "text": "yêu cầu"},
                                               "data": f"ap:{sid}:{what}"}}


def test_pressing_approve_in_telegram_approves_and_updates_the_message(admin, student, tele, fake_ai):
    sid = scan(admin).json()["data"]["session_id"]
    notifier.flush()
    tele.clear()
    telegram_bot.handle_update(_callback(sid, "y"))
    assert status(admin, sid)["approval"] == "approved"
    assert len(fake_ai["trigger"]) == 1
    names = [n for n, _ in tele]
    assert "answerCallbackQuery" in names and "editMessageText" in names
    edit = [kw for n, kw in tele if n == "editMessageText"][0]["data"]
    assert "Đã duyệt" in edit["text"] and "ad" in edit["text"]
    assert "reply_markup" not in edit or "ap:" not in edit.get("reply_markup", "")     # nút đã được gỡ


def test_pressing_reject_in_telegram_rejects(admin, student, tele):
    sid = scan(admin).json()["data"]["session_id"]
    telegram_bot.handle_update(_callback(sid, "n"))
    assert status(admin, sid)["reason"] == "approval_rejected"


def test_buttons_from_another_chat_are_ignored(admin, student, tele):
    sid = scan(admin).json()["data"]["session_id"]
    tele.clear()
    telegram_bot.handle_update(_callback(sid, "y", chat=777))
    assert status(admin, sid)["approval"] == "pending"
    assert [n for n, _ in tele] == ["answerCallbackQuery"]              # chỉ trả lời "không có quyền", không đổi gì


def test_a_late_telegram_press_is_told_it_expired(admin, student, tele):
    sid = scan(admin).json()["data"]["session_id"]
    expire(sid)
    tele.clear()
    telegram_bot.handle_update(_callback(sid, "y"))
    answer = [kw for n, kw in tele if n == "answerCallbackQuery"][0]["data"]
    assert "hết hạn" in answer["text"].lower() or "xử lý" in answer["text"].lower()


def test_garbage_callback_data_is_ignored(admin, student, tele):
    telegram_bot.handle_update({"update_id": 2, "callback_query": {"id": "x", "from": {"id": 1}, "data": "hello",
                                                                    "message": {"message_id": 1, "chat": {"id": 555}}}})
    telegram_bot.handle_update({"update_id": 3, "message": {"text": "hi", "chat": {"id": 555}}})


# ---------- chọn thời hạn khi duyệt: lần này / theo giờ / cả ngày ----------
def approve(client, sid, **body):
    return client.post(f"/api/v1/access/approvals/{sid}/approve", json=body) if body else decide(client, sid, "approve")


def at(monkeypatch, utc):
    monkeypatch.setattr(schedule_service, "now_utc", lambda: utc)


def test_approve_once_asks_again_on_the_next_scan(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    approve(admin, sid)
    assert scan(admin).json()["action"] == "await_approval"


def test_approve_for_hours_lets_the_user_in_without_asking_until_it_expires(admin, student, monkeypatch):
    sid = scan(admin).json()["data"]["session_id"]
    assert approve(admin, sid, scope="hours", hours=2).status_code == 200
    r = scan(admin)
    assert r.status_code == 202 and r.json()["action"] == "scan_face"           # trong 2 giờ: chỉ thẻ + (PIN) + mặt
    at(monkeypatch, MON_1900 + timedelta(hours=1, minutes=59))
    assert scan(admin).json()["action"] == "scan_face"
    at(monkeypatch, MON_1900 + timedelta(hours=2, minutes=1))
    assert scan(admin).json()["action"] == "await_approval"                     # hết 2 giờ: lại phải duyệt


def test_approve_for_the_day_lasts_until_local_midnight(admin, student, monkeypatch):
    sid = scan(admin).json()["data"]["session_id"]                               # 19:00 giờ VN
    assert approve(admin, sid, scope="day").status_code == 200
    at(monkeypatch, MON_1900 + timedelta(hours=4, minutes=30))                  # 23:30 cùng ngày
    assert scan(admin).json()["action"] == "scan_face"
    at(monkeypatch, MON_1900 + timedelta(hours=5, minutes=30))                  # 00:30 hôm sau
    assert scan(admin).json()["action"] == "await_approval"


def test_grant_still_needs_pin_and_face(admin, with_pin, fake_ai):
    sid = scan(admin).json()["data"]["session_id"]
    approve(admin, sid, scope="day")
    r = scan(admin)
    assert r.json()["action"] == "enter_pin" and fake_ai["trigger"] == []        # được miễn duyệt, KHÔNG được miễn PIN / mặt


@pytest.mark.parametrize("hours", [0, 25, -1])
def test_hours_must_be_between_1_and_24(admin, student, hours):
    sid = scan(admin).json()["data"]["session_id"]
    assert approve(admin, sid, scope="hours", hours=hours).status_code == 422
    assert status(admin, sid)["approval"] == "pending"                           # chưa quyết định gì


def test_unknown_scope_is_rejected(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    assert approve(admin, sid, scope="forever").status_code == 422


def test_rejecting_grants_nothing(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    decide(admin, sid, "reject")
    assert admin.get("/api/v1/access/grants").json() == []
    assert scan(admin).json()["action"] == "await_approval"


def test_grants_are_listed_and_can_be_revoked(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    approve(admin, sid, scope="day")
    rows = admin.get("/api/v1/access/grants").json()
    assert len(rows) == 1 and rows[0]["student_id"] == "B23DCAT286" and rows[0]["granted_by"] == "admin"
    assert admin.delete(f"/api/v1/access/grants/{rows[0]['id']}").status_code == 200
    assert admin.get("/api/v1/access/grants").json() == []
    assert scan(admin).json()["action"] == "await_approval"


def test_only_admin_manages_grants(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    approve(admin, sid, scope="day")
    gid = admin.get("/api/v1/access/grants").json()[0]["id"]
    admin.post("/api/v1/auth/logout")
    admin.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert admin.get("/api/v1/access/grants").status_code == 403
    assert admin.delete(f"/api/v1/access/grants/{gid}").status_code == 403


def test_a_grant_does_not_revive_a_revoked_card(admin, student):
    sid = scan(admin).json()["data"]["session_id"]
    approve(admin, sid, scope="day")
    with SessionLocal() as db:
        db.query(Card).one().status = "revoked"
        db.commit()
    r = scan(admin)
    assert r.status_code == 403 and r.json()["data"]["reason"] == "card_revoked"


def test_telegram_day_button_grants_the_whole_day(admin, student, tele, monkeypatch):
    sid = scan(admin).json()["data"]["session_id"]
    telegram_bot.handle_update(_callback(sid, "d"))
    assert admin.get("/api/v1/access/grants").json()[0]["granted_by"] == "telegram:ad"
    assert scan(admin).json()["action"] == "scan_face"
    edit = [kw for n, kw in tele if n == "editMessageText"][-1]["data"]
    assert "cả ngày" in edit["text"].lower()


def test_telegram_hours_button_grants_that_many_hours(admin, student, tele, monkeypatch):
    sid = scan(admin).json()["data"]["session_id"]
    telegram_bot.handle_update(_callback(sid, "h2"))
    g = admin.get("/api/v1/access/grants").json()[0]
    assert 119 <= g["minutes_left"] <= 120
