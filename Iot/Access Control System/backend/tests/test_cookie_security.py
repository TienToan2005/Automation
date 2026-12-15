"""Cookie đăng nhập: chỉ gửi qua HTTPS khi web được đưa ra Internet (tunnel đặt X-Forwarded-Proto: https)."""
LOGIN = {"student_id": "admin", "password": "admin123"}


def _cookie_header(resp):
    return resp.headers.get("set-cookie", "")


def test_cookie_is_secure_behind_an_https_proxy(client):
    r = client.post("/api/v1/auth/login", json=LOGIN, headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert "secure" in _cookie_header(r).lower()
    assert "httponly" in _cookie_header(r).lower()


def test_cookie_stays_usable_over_plain_http_in_the_lab(client):
    r = client.post("/api/v1/auth/login", json=LOGIN)
    assert r.status_code == 200
    assert "secure" not in _cookie_header(r).lower()


def test_cookie_is_secure_when_cloudflare_reports_https(client):
    """Cloudflare Tunnel báo giao thức gốc của khách qua CF-Visitor, không phải lúc nào cũng có X-Forwarded-Proto."""
    r = client.post("/api/v1/auth/login", json=LOGIN, headers={"CF-Visitor": '{"scheme":"https"}'})
    assert "secure" in _cookie_header(r).lower()


def test_cookie_secure_can_be_forced_by_setting(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "cookie_secure", True)
    r = client.post("/api/v1/auth/login", json=LOGIN)
    assert "secure" in _cookie_header(r).lower()
