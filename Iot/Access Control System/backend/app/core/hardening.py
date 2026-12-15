"""Bảo mật khi web được đưa ra Internet (Cloudflare Tunnel): chặn dò mật khẩu, header bảo mật, ẩn đường của board / AI.

Yêu cầu đến từ Internet luôn mang header CF-Connecting-IP do Cloudflare thêm vào; yêu cầu từ board, AI hay trình duyệt trong mạng lab thì không.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from .config import settings

# Đường chỉ board / AI dùng: người ngoài Internet không có lý do gọi tới nên không cho thấy (404, không phải 401, để khỏi lộ sự tồn tại)
DEVICE_PREFIXES = ("/api/v1/access/card-scan", "/api/v1/access/verify", "/api/v1/access/session/", "/api/v1/access/exit",
                   "/api/v1/device/")
DOC_PATHS = ("/docs", "/redoc", "/openapi.json")

CSP = "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"


def is_public(request: Request) -> bool:
    return "cf-connecting-ip" in request.headers


def client_ip(request: Request) -> str:
    h = request.headers
    return (h.get("cf-connecting-ip") or h.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "?"))


def is_https(request: Request) -> bool:
    return (request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
            or '"https"' in request.headers.get("cf-visitor", "").lower())


class LoginGuard:
    """Đếm đăng nhập SAI trong cửa sổ trượt. Hai tầng: (địa chỉ, tài khoản) và riêng địa chỉ. Đăng nhập đúng xóa bộ đếm của cặp đó."""

    def __init__(self):
        self._lock = threading.Lock()
        self._fails: dict[str, deque] = defaultdict(deque)

    def _keys(self, ip: str, account: str):
        return (f"pair:{ip}:{account.lower()}", settings.login_pair_limit), (f"ip:{ip}", settings.login_ip_limit)

    def _prune(self, key: str, now: float) -> deque:
        q = self._fails[key]
        while q and now - q[0] > settings.login_window_s:
            q.popleft()
        return q

    def retry_after(self, ip: str, account: str) -> int:
        """Số giây còn bị khóa, 0 nếu được phép thử."""
        now = time.monotonic()
        with self._lock:
            wait = 0
            for key, limit in self._keys(ip, account):
                q = self._prune(key, now)
                if len(q) >= limit:
                    wait = max(wait, int(settings.login_window_s - (now - q[0])) + 1)
            return wait

    def fail(self, ip: str, account: str) -> None:
        now = time.monotonic()
        with self._lock:
            for key, _ in self._keys(ip, account):
                self._prune(key, now).append(now)

    def success(self, ip: str, account: str) -> None:
        with self._lock:
            self._fails.pop(f"pair:{ip}:{account.lower()}", None)

    def clear(self) -> None:
        with self._lock:
            self._fails.clear()


login_guard = LoginGuard()


class HardeningMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if is_public(request) and settings.hide_device_api_from_internet and (path.startswith(DEVICE_PREFIXES) or path in DOC_PATHS):
            resp: Response = JSONResponse({"detail": "Not Found"}, status_code=404)
        else:
            resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"        # trang đăng ký khuôn mặt cần camera trình duyệt
        resp.headers["Content-Security-Policy"] = CSP
        if is_https(request):
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp
