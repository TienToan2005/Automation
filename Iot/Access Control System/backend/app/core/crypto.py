"""Mã hóa dữ liệu sinh trắc (vector khuôn mặt) khi lưu trong cơ sở dữ liệu.

Khóa Fernet lấy từ LAB_DATA_KEY. Không có khóa thì giữ nguyên chữ thô (tương thích ngược, có cảnh báo lúc khởi động).
Giá trị mã hóa có tiền tố "enc:v1:" nên đọc được cả dòng cũ chưa mã hóa. Mất khóa là mất dữ liệu khuôn mặt: phải sao lưu khóa riêng.
"""
import logging

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text

from .config import settings

PREFIX = "enc:v1:"
log = logging.getLogger("crypto")


def _fernet() -> Fernet | None:
    key = (settings.data_key or "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        log.error("LAB_DATA_KEY không hợp lệ (cần 32 byte base64 url-safe): dữ liệu khuôn mặt KHÔNG được mã hóa")
        return None


def encrypt_text(plain: str) -> str:
    f = _fernet()
    return PREFIX + f.encrypt(plain.encode()).decode() if f else plain


def decrypt_text(stored: str) -> str | None:
    """Trả chữ gốc; dòng cũ chưa mã hóa trả nguyên; sai khóa / hỏng dữ liệu trả None thay vì dữ liệu rác."""
    if not stored.startswith(PREFIX):
        return stored
    f = _fernet()
    if f is None:
        return None
    try:
        return f.decrypt(stored[len(PREFIX):].encode()).decode()
    except InvalidToken:
        return None


def encrypt_existing_embeddings() -> int:
    """Chạy lúc khởi động: mã hóa các vector còn ở dạng chữ thô. Trả số dòng đã chuyển."""
    if _fernet() is None:
        return 0
    from .database import SessionLocal
    changed = 0
    with SessionLocal() as db:
        rows = db.execute(text("select id, face_embedding from users where face_embedding is not null")).all()
        for uid, raw in rows:
            if raw and not raw.startswith(PREFIX):
                db.execute(text("update users set face_embedding=:e where id=:i"), {"e": encrypt_text(raw), "i": uid})
                changed += 1
        db.commit()
    return changed
