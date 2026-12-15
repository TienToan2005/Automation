"""Lớp xác thực thứ hai bằng mã PIN (thẻ -> PIN -> khuôn mặt) và cảm biến cửa (cạy cửa, cửa mở quá lâu)."""
import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AccessLog, Alert, AuthSession, Card
from app.services import device_registry

DEV = {"X-Device-Token": "dev-device-token"}
SVC = {"X-Service-Token": "dev-service-token"}


def scan(client, uid="a123"):
    return client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": uid}, headers=DEV)


def enter_pin(client, session_id, pin):
    return client.post(f"/api/v1/access/session/{session_id}/pin", json={"pin": pin}, headers=DEV)


def verify(client, session_id, result="granted", reason="ok"):
    return client.post("/api/v1/access/verify", headers=SVC, json={
        "session_id": session_id, "student_id": "B23DCAT286", "camera_id": "cam", "result": result, "reason": reason,
        "confidence_score": 0.7, "liveness": {"pad_score": 0.9, "challenge_type": "blink", "passed": True}})


@pytest.fixture()
def with_pin(admin, student):
    assert admin.post(f"/api/v1/users/{student}/pin", json={"pin": "2468"}).status_code == 200
    return student


# ---------- quản lý PIN ----------
def test_pin_is_stored_hashed_and_never_returned(admin, with_pin):
    body = admin.get(f"/api/v1/users/{with_pin}").json()
    assert body["has_pin"] is True and "2468" not in str(body)
    with SessionLocal() as db:
        from app.models import User
        u = db.get(User, with_pin)
        assert u.pin_hash and "2468" not in u.pin_hash


@pytest.mark.parametrize("bad", ["12", "123456789", "12a4", "", "12 4"])
def test_pin_must_be_4_to_8_digits(admin, student, bad):
    assert admin.post(f"/api/v1/users/{student}/pin", json={"pin": bad}).status_code == 422


def test_admin_can_remove_a_pin(admin, with_pin):
    assert admin.delete(f"/api/v1/users/{with_pin}/pin").status_code == 200
    assert admin.get(f"/api/v1/users/{with_pin}").json()["has_pin"] is False


def test_student_sets_own_pin_only_with_password(client, student):
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert client.post("/api/v1/auth/me/pin", json={"password": "sai", "pin": "1357"}).status_code == 400
    assert client.post("/api/v1/auth/me/pin", json={"password": "123456", "pin": "1357"}).status_code == 200
    assert client.post(f"/api/v1/users/{student}/pin", json={"pin": "0000"}).status_code == 403     # không đặt PIN qua API admin


# ---------- luồng thẻ -> PIN -> khuôn mặt ----------
def test_user_without_pin_goes_straight_to_face(client, student, fake_ai):
    r = scan(client)
    assert r.status_code == 202 and r.json()["action"] == "scan_face"
    assert len(fake_ai["trigger"]) == 1


def test_card_with_pin_waits_for_pin_before_the_camera(client, with_pin, fake_ai):
    r = scan(client)
    assert r.status_code == 202 and r.json()["action"] == "enter_pin"
    assert fake_ai["trigger"] == []                                   # chưa bật camera
    sid = r.json()["data"]["session_id"]
    r = enter_pin(client, sid, "2468")
    assert r.status_code == 202 and r.json()["action"] == "scan_face"
    assert len(fake_ai["trigger"]) == 1
    assert verify(client, sid).json()["action"] == "open_door"


def test_face_result_before_the_pin_cannot_open_the_door(client, with_pin):
    sid = scan(client).json()["data"]["session_id"]
    r = verify(client, sid)
    assert r.status_code == 403 and r.json()["action"] == "none"


def test_wrong_pins_end_the_session_with_one_alert(client, with_pin):
    sid = scan(client).json()["data"]["session_id"]
    r1, r2 = enter_pin(client, sid, "1111"), enter_pin(client, sid, "2222")
    assert r1.status_code == 403 and r1.json()["data"]["attempts_left"] == 2
    assert r2.json()["data"]["attempts_left"] == 1
    r3 = enter_pin(client, sid, "3333")
    assert r3.json()["data"]["attempts_left"] == 0 and r3.json()["data"]["reason"] == "pin_wrong"
    assert enter_pin(client, sid, "2468").status_code == 409          # phiên đã đóng: đúng PIN cũng vô ích
    with SessionLocal() as db:
        assert db.query(AuthSession).filter_by(session_id=sid).one().state == "denied"
        assert db.query(AccessLog).filter(AccessLog.reason == "pin_wrong").count() == 3
        assert db.query(Alert).filter(Alert.reason == "pin_wrong").count() == 1


def test_repeated_wrong_pins_lock_the_card(client, with_pin, monkeypatch):
    monkeypatch.setattr(settings, "pin_lock_threshold", 4)
    for pins in (["1", "2", "3"], ["4"]):
        sid = scan(client).json()["data"]["session_id"]
        for p in pins:
            enter_pin(client, sid, p * 4)
    with SessionLocal() as db:
        card = db.query(Card).filter_by(uid="A123").one()
        assert card.locked_until is not None and card.lock_reason == "pin_wrong"
    assert scan(client).json()["data"]["reason"] == "card_locked"


def test_pin_step_times_out(client, with_pin, monkeypatch):
    monkeypatch.setattr(settings, "pin_step_s", -1)
    sid = scan(client).json()["data"]["session_id"]
    assert enter_pin(client, sid, "2468").status_code == 409
    assert client.get(f"/api/v1/access/session/{sid}", headers=DEV).json()["status"] == "timeout"


def test_pin_can_be_required_for_everyone(client, student, monkeypatch):
    monkeypatch.setattr(settings, "pin_required", True)
    r = scan(client)
    assert r.status_code == 403 and r.json()["data"]["reason"] == "pin_not_set"


def test_unknown_session_for_pin(client):
    assert enter_pin(client, "khongco", "1234").status_code == 404


# ---------- cảm biến cửa ----------
class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t


@pytest.fixture()
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(device_registry, "time", c)
    return c


def beat(client, relay=0, door=None):
    body = {"device_id": "door-esp32-01", "state": "WAIT_CARD", "relay": relay}
    if door is not None:
        body["door"] = door
    return client.post("/api/v1/device/heartbeat", json=body, headers=DEV)


def alerts(reason):
    with SessionLocal() as db:
        return db.query(Alert).filter(Alert.reason == reason).all()


def test_door_opened_while_locked_is_a_forced_entry(client, clock):
    beat(client, door=0)
    clock.t += 3
    beat(client, door=1)
    a = alerts("door_forced")
    assert len(a) == 1 and a[0].level == "high"
    with SessionLocal() as db:
        assert db.query(AccessLog).filter(AccessLog.reason == "door_opened").count() == 1


def test_flapping_door_raises_one_forced_alert_per_cooldown(client, clock):
    beat(client, door=0)
    for _ in range(5):                                    # cánh cửa bìa rung: mở / đóng liên tục khi bấm phím
        clock.t += 3
        beat(client, door=1)
        clock.t += 1
        beat(client, door=0)
    assert len(alerts("door_forced")) == 1
    clock.t += settings.door_forced_cooldown_s
    beat(client, door=1)
    assert len(alerts("door_forced")) == 2


def test_door_opened_after_unlock_is_normal(client, clock):
    beat(client, door=0)
    clock.t += 1
    beat(client, relay=1, door=0)
    clock.t += 1
    beat(client, relay=1, door=1)
    clock.t += 5
    beat(client, relay=0, door=1)                         # khóa lại khi cửa còn mở: bình thường
    clock.t += 3
    beat(client, relay=0, door=0)
    assert alerts("door_forced") == []


def test_door_opened_just_after_relock_is_still_normal(client, clock):
    beat(client, relay=1, door=0)
    clock.t += 1
    beat(client, relay=0, door=0)
    clock.t += settings.door_forced_grace_s - 1
    beat(client, relay=0, door=1)
    assert alerts("door_forced") == []


def test_door_held_open_alerts_once(client, clock):
    beat(client, relay=1, door=0)
    beat(client, relay=1, door=1)
    beat(client, relay=0, door=1)
    clock.t += settings.door_open_alert_s - 1
    beat(client, door=1)
    assert alerts("door_held_open") == []
    clock.t += 2
    beat(client, door=1)
    clock.t += 30
    beat(client, door=1)
    assert len(alerts("door_held_open")) == 1
    beat(client, door=0)
    with SessionLocal() as db:
        assert db.query(AccessLog).filter(AccessLog.reason == "door_held_open").count() == 1     # nhật ký ghi đủ, không chỉ cảnh báo
        assert db.query(AccessLog).filter(AccessLog.reason == "door_closed").count() == 1


def test_board_without_a_door_sensor_reports_nothing(client, clock):
    beat(client)
    clock.t += 100
    beat(client)
    assert alerts("door_forced") == [] and alerts("door_held_open") == []
