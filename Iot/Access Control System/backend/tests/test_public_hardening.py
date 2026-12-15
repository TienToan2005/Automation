"""Web đưa ra Internet qua Cloudflare Tunnel: chặn dò mật khẩu, thêm header bảo mật, và chỉ trong mạng lab mới gọi được đường của board / AI."""
import pytest

GOOD = {"student_id": "admin", "password": "admin123"}
BAD = {"student_id": "admin", "password": "sai-mat-khau"}


def _from(ip):
    return {"CF-Connecting-IP": ip}


# ---------- Chặn dò mật khẩu ----------
def test_repeated_wrong_passwords_lock_that_address_out(client):
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json=BAD, headers=_from("1.1.1.1")).status_code == 401
    r = client.post("/api/v1/auth/login", json=GOOD, headers=_from("1.1.1.1"))      # đúng mật khẩu nhưng đang bị khóa
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_lockout_does_not_affect_other_addresses(client):
    for _ in range(5):
        client.post("/api/v1/auth/login", json=BAD, headers=_from("2.2.2.2"))
    assert client.post("/api/v1/auth/login", json=GOOD, headers=_from("3.3.3.3")).status_code == 200


def test_successful_login_clears_the_failure_count(client):
    for _ in range(4):
        client.post("/api/v1/auth/login", json=BAD, headers=_from("4.4.4.4"))
    assert client.post("/api/v1/auth/login", json=GOOD, headers=_from("4.4.4.4")).status_code == 200
    for _ in range(4):
        assert client.post("/api/v1/auth/login", json=BAD, headers=_from("4.4.4.4")).status_code == 401
    assert client.post("/api/v1/auth/login", json=GOOD, headers=_from("4.4.4.4")).status_code == 200


def test_guessing_many_accounts_from_one_address_is_also_limited(client):
    codes = [client.post("/api/v1/auth/login", json={"student_id": f"user{i}", "password": "x"}, headers=_from("5.5.5.5")).status_code
             for i in range(25)]
    assert 429 in codes


# ---------- Header bảo mật ----------
def test_security_headers_are_present(client):
    h = client.get("/login").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["referrer-policy"] == "no-referrer"


def test_hsts_only_for_https_traffic(client):
    assert "strict-transport-security" not in client.get("/login").headers
    assert "max-age" in client.get("/login", headers={"CF-Visitor": '{"scheme":"https"}', **_from("6.6.6.6")}).headers["strict-transport-security"]


# ---------- Đường của board / AI không đi qua Internet ----------
@pytest.mark.parametrize("method, path", [
    ("post", "/api/v1/access/card-scan"), ("post", "/api/v1/access/verify"), ("get", "/api/v1/access/session/abc"),
    ("post", "/api/v1/access/session/abc/cancel"), ("post", "/api/v1/access/exit"), ("post", "/api/v1/device/heartbeat"),
])
def test_device_and_ai_endpoints_are_hidden_from_the_internet(client, method, path):
    body = {"json": {}} if method == "post" else {}
    assert getattr(client, method)(path, headers=_from("7.7.7.7"), **body).status_code == 404
    assert getattr(client, method)(path, **body).status_code != 404          # trong mạng lab vẫn gọi được (bị từ chối vì thiếu token)


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_hidden_from_the_internet(client, path):
    assert client.get(path, headers=_from("8.8.8.8")).status_code == 404
    assert client.get(path).status_code == 200


def test_admin_web_still_works_through_the_tunnel(client):
    r = client.post("/api/v1/auth/login", json=GOOD, headers=_from("9.9.9.9"))
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=_from("9.9.9.9")).status_code == 200
