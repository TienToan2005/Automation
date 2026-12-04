"""Đẩy sự kiện cửa lên ThingsBoard: chỉ khi đã cấu hình, chỉ sau khi commit, lỗi mạng không làm hỏng request."""
import pytest

from app.core.config import settings
from app.services import thingsboard

URL = "https://tb.example/api/v1/TOKEN/telemetry"


@pytest.fixture()
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(thingsboard, "_dispatch", out.append)
    return out


def _scan(client):
    return client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": "zzzz"}, headers={"X-Device-Token": "dev-device-token"})


def test_disabled_by_default_sends_nothing(client, sent):
    _scan(client)
    assert sent == []


def test_card_scan_is_pushed_after_commit(client, sent, monkeypatch):
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    _scan(client)
    assert len(sent) == 1
    p = sent[0]
    assert p["event"] == "card_scan" and p["result"] == "denied" and p["reason"]
    assert p["granted"] == 0 and "ts" not in p


def test_granted_flag(client, sent, monkeypatch, student):
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    sent.clear()
    r = client.post("/api/v1/access/card-scan", json={"device_id": "door-esp32-01", "uid": "a123"}, headers={"X-Device-Token": "dev-device-token"})
    assert r.status_code == 202
    assert sent and sent[-1]["student_id"] == "B23DCAT286"


def test_rollback_sends_nothing(sent, monkeypatch):
    from app.core.database import SessionLocal
    from app.models import AccessLog
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    with SessionLocal() as db:
        db.add(AccessLog(event="card_scan", result="denied", reason="x"))
        db.flush()
        db.rollback()
    assert sent == []


def test_network_error_is_swallowed(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("mat mang")
    monkeypatch.setattr(thingsboard.requests, "post", boom)
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    thingsboard._post({"event": "x"})          # không được ném ra


def test_post_uses_configured_url(monkeypatch):
    seen = {}
    monkeypatch.setattr(thingsboard.requests, "post", lambda url, json=None, timeout=None: seen.update(url=url, json=json, t=timeout))
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    thingsboard._post({"event": "x"})
    assert seen["url"] == URL and seen["json"] == {"event": "x"} and seen["t"]


# ---------- Nút "Giám sát ThingsBoard": chỉ admin thấy, chỉ khi có cấu hình, chỉ nhận http(s) ----------
LINK = "https://thingsboard.cloud/dashboards/shared/c1/d1"


def test_status_has_no_dashboard_link_by_default(admin):
    tb = admin.get("/api/v1/system/status").json()["thingsboard"]
    assert tb == {"push": False, "dashboard_url": None}


def test_status_exposes_the_dashboard_link_to_admin_only(admin, student, monkeypatch):
    monkeypatch.setattr(settings, "thingsboard_dashboard_url", LINK)
    monkeypatch.setattr(settings, "thingsboard_url", URL)
    assert admin.get("/api/v1/system/status").json()["thingsboard"] == {"push": True, "dashboard_url": LINK}
    admin.post("/api/v1/auth/logout")
    admin.post("/api/v1/auth/login", json={"student_id": "B23DCAT286", "password": "123456"})
    assert admin.get("/api/v1/system/status").status_code == 403, "sinh viên không lấy được link"


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "data:text/html,x", "//evil.example", "ftp://x", "thingsboard.cloud/x"])
def test_only_http_and_https_links_are_exposed(admin, monkeypatch, bad):
    monkeypatch.setattr(settings, "thingsboard_dashboard_url", bad)
    assert admin.get("/api/v1/system/status").json()["thingsboard"]["dashboard_url"] is None


def test_dashboard_page_has_the_button_hook_and_never_embeds_the_link(admin):
    html = admin.get("/dashboard").text
    assert 'id="tbBox"' in html, "có chỗ đặt nút"
    assert "thingsboard.cloud" not in html, "link không được ghi cứng vào HTML (đi qua API, chỉ admin)"


def test_door_events_are_not_counted_as_extra_grants():
    """Mỗi lần vào ghi 2 dòng (xác thực mặt được phép + cửa mở): chỉ dòng xác thực được tính là một lượt vào."""
    from app.models import AccessLog, AccessResult
    face = AccessLog(event="face_verify", result=AccessResult.GRANTED, reason="ok", device="cam", student_id="S1")
    door = AccessLog(event="door_event", result=AccessResult.GRANTED, reason="door_unlocked", device="door-esp32-01")
    assert thingsboard._payload(face)["granted"] == 1
    assert thingsboard._payload(door)["granted"] == 0
