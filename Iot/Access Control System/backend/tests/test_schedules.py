"""Quyền ra vào theo lịch: thứ trong tuần, khung giờ, khoảng ngày; lịch chung và lịch riêng. Giờ tính theo giờ Việt Nam (UTC+7)."""
from datetime import date, datetime

import pytest

from app.core.database import SessionLocal
from app.models import AccessLog, AccessSchedule, Alert
from app.services import schedule_service

HDR = {"X-Device-Token": "dev-device-token"}
SVC = {"X-Service-Token": "dev-service-token"}
# 2026-12-07 là thứ Hai. Giờ truyền vào là UTC; 02:00 UTC = 09:00 giờ Việt Nam.
MON_0900 = datetime(2026, 12, 7, 2, 0)
MON_1900 = datetime(2026, 12, 7, 12, 0)


def rule(**kw):
    base = dict(weekdays="0,1,2,3,4", start_time="08:00", end_time="17:00", valid_from=None, valid_to=None)
    base.update(kw)
    return AccessSchedule(**base)


@pytest.fixture()
def clock(monkeypatch):
    """Đặt 'bây giờ' cho phần kiểm tra lịch."""
    def set_(utc):
        monkeypatch.setattr(schedule_service, "now_utc", lambda: utc)
    return set_


def scan(client, uid="a123"):
    return client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": uid}, headers=HDR)


# ---------- luật khớp thời gian ----------
@pytest.mark.parametrize("utc, ok", [
    (MON_0900, True),
    (MON_1900, False),                              # 19:00, ngoài khung
    (datetime(2026, 12, 6, 2, 0), False),           # Chủ nhật 09:00
    (datetime(2026, 12, 7, 1, 0), True),            # đúng 08:00: tính trong khung
    (datetime(2026, 12, 7, 10, 0), False),          # đúng 17:00: hết khung
])
def test_window_matches_local_weekday_and_time(utc, ok):
    assert schedule_service.matches(rule(), utc) is ok


def test_overnight_window_belongs_to_the_start_day():
    r = rule(weekdays="0", start_time="22:00", end_time="02:00")
    assert schedule_service.matches(r, datetime(2026, 12, 7, 16, 0))       # thứ Hai 23:00
    assert schedule_service.matches(r, datetime(2026, 12, 7, 18, 0))       # rạng sáng thứ Ba 01:00, vẫn thuộc ca thứ Hai
    assert not schedule_service.matches(r, datetime(2026, 12, 6, 18, 0))   # rạng sáng thứ Hai 01:00 thuộc ca Chủ nhật


def test_date_range_is_inclusive():
    r = rule(valid_from=date(2026, 12, 7), valid_to=date(2026, 12, 7))
    assert schedule_service.matches(r, MON_0900)
    assert not schedule_service.matches(r, datetime(2026, 12, 8, 2, 0))


# ---------- áp dụng lúc quẹt thẻ ----------
def test_without_any_rule_access_is_unrestricted(client, student, clock):
    clock(MON_1900)
    assert scan(client).status_code == 202


def test_global_rule_holds_outside_hours_for_approval_with_one_alert_and_no_card_lock(client, student, clock):
    with SessionLocal() as db:
        db.add(rule())
        db.commit()
    clock(MON_1900)
    for _ in range(4):
        r = scan(client)
        assert r.status_code == 202 and r.json()["action"] == "await_approval"       # chờ admin duyệt, chưa từ chối (xem test_approval.py)
    with SessionLocal() as db:
        assert db.query(Alert).filter(Alert.reason == "outside_schedule").count() == 1       # không nhân bản cảnh báo
    clock(MON_0900)
    assert scan(client).status_code == 202                                                    # thẻ không bị khóa


def test_personal_rule_replaces_the_global_rule(client, student, clock):
    with SessionLocal() as db:
        db.add(rule())
        db.add(rule(user_id=student, start_time="18:00", end_time="21:00"))
        db.commit()
    clock(MON_1900)
    assert scan(client).status_code == 202
    clock(MON_0900)
    r = scan(client)
    assert r.status_code == 202 and r.json()["action"] == "await_approval"


def test_permission_is_rechecked_when_the_face_result_arrives(client, student, clock):
    with SessionLocal() as db:
        db.add(rule())
        db.commit()
    clock(MON_0900)
    session_id = scan(client).json()["data"]["session_id"]
    clock(MON_1900)                                  # hết giờ trong lúc đang quét mặt
    r = client.post("/api/v1/access/verify", headers=SVC, json={
        "session_id": session_id, "student_id": "B23DCAT286", "camera_id": "cam", "result": "granted", "reason": "ok",
        "confidence_score": 0.7, "liveness": {"pad_score": 0.9, "challenge_type": "blink", "passed": True}})
    assert r.status_code == 403 and r.json()["action"] == "none"


# ---------- API quản trị ----------
def test_admin_manages_rules_and_changes_are_audited(admin, student):
    body = {"user_id": student, "weekdays": [0, 2], "start_time": "08:00", "end_time": "11:30"}
    r = admin.post("/api/v1/schedules", json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    listed = admin.get(f"/api/v1/schedules?user_id={student}").json()
    assert listed[0]["weekdays"] == [0, 2] and listed[0]["end_time"] == "11:30"
    assert admin.get("/api/v1/schedules").json() == []                                       # không có lịch chung
    assert admin.delete(f"/api/v1/schedules/{rid}").status_code == 200
    with SessionLocal() as db:
        assert db.query(AccessLog).filter(AccessLog.note.like("%lịch ra vào%")).count() == 2


@pytest.mark.parametrize("bad", [
    {"weekdays": [], "start_time": "08:00", "end_time": "09:00"},
    {"weekdays": [7], "start_time": "08:00", "end_time": "09:00"},
    {"weekdays": [0], "start_time": "25:00", "end_time": "09:00"},
    {"weekdays": [0], "start_time": "08:00", "end_time": "08:00"},
    {"weekdays": [0], "start_time": "08:00", "end_time": "09:00", "valid_from": "2026-12-10", "valid_to": "2026-12-01"},
])
def test_invalid_rules_are_rejected(admin, bad):
    assert admin.post("/api/v1/schedules", json=bad).status_code == 422


def test_students_cannot_change_schedules(client, student):
    client.post("/api/v1/auth/logout")
    client.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert client.get("/api/v1/schedules").status_code == 403
    assert client.post("/api/v1/schedules", json={"weekdays": [0], "start_time": "00:00", "end_time": "23:59"}).status_code == 403


def test_deleting_a_user_removes_their_rules(admin, student):
    admin.post("/api/v1/schedules", json={"user_id": student, "weekdays": [0], "start_time": "08:00", "end_time": "09:00"})
    assert admin.delete(f"/api/v1/users/{student}").status_code == 200
    with SessionLocal() as db:
        assert db.query(AccessSchedule).count() == 0
