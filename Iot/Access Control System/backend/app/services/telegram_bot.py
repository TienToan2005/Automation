"""Nhận nút bấm Duyệt / Từ chối từ Telegram (yêu cầu quẹt thẻ ngoài lịch).

Backend chạy trong mạng nội bộ nên không có địa chỉ công khai cho webhook: dùng long polling getUpdates ở một luồng nền,
chỉ chạy khi đã cấu hình LAB_TELEGRAM_*. Chỉ nút bấm trong ĐÚNG cuộc trò chuyện LAB_TELEGRAM_CHAT_ID mới có hiệu lực
(nên là chat riêng với admin, hoặc nhóm chỉ gồm admin: ai bấm được trong nhóm đều là người duyệt)."""
import json
import logging
import re
import threading

import requests

from ..core.config import settings
from ..core.database import SessionLocal
from . import access_service as svc
from .notifier import _redact, telegram_configured

log = logging.getLogger("telegram_bot")
CALLBACK = re.compile(r"ap:([0-9a-f]{12}):(y|n|d|h([1-9]|1[0-9]|2[0-4]))")
NO_BUTTONS = json.dumps({"inline_keyboard": []})


def _api(method: str, data: dict) -> None:
    try:
        requests.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}", data=data, timeout=10)
    except Exception as e:
        log.warning("Telegram %s lỗi: %s", method, _redact(f"{type(e).__name__}: {e}"))


def _answer(callback_id: str, text: str) -> None:
    _api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text, "show_alert": "false"})


def handle_update(update: dict) -> None:
    cq = update.get("callback_query")
    if not cq:
        return
    message = cq.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id", ""))
    match = CALLBACK.fullmatch(cq.get("data") or "")
    if chat_id != str(settings.telegram_chat_id):
        _answer(cq.get("id", ""), "Bạn không có quyền duyệt.")
        return
    if not match:
        _answer(cq.get("id", ""), "Nút này không còn dùng được.")
        return
    session_id, code_ = match.group(1), match.group(2)
    approve = code_ != "n"
    scope, hours = ("day", 2) if code_ == "d" else ("hours", int(match.group(3))) if code_.startswith("h") else ("once", 2)
    sender = cq.get("from") or {}
    actor = "telegram:" + str(sender.get("username") or sender.get("id") or "?")
    with SessionLocal() as db:
        code, body = svc.resolve_approval(db, session_id, approve, actor, scope, hours)
    if code != 200:
        _answer(cq["id"], body.get("message", "Không xử lý được"))
        return
    how = {"day": "cả ngày", "hours": f"{hours} giờ"}.get(scope, "lần này")
    verdict = f"✅ Đã duyệt ({how}) bởi {actor}" if approve else f"❌ Đã từ chối bởi {actor}"
    _answer(cq["id"], "Đã duyệt" if approve else "Đã từ chối")
    if message.get("message_id"):
        _api("editMessageText", {"chat_id": chat_id, "message_id": message["message_id"],
                                 "text": f"{message.get('text', '')}\n\n{verdict}", "reply_markup": NO_BUTTONS})


def _run(stop: threading.Event) -> None:
    offset = None
    while not stop.is_set():
        try:
            params = {"timeout": 25, "allowed_updates": json.dumps(["callback_query"])}
            if offset is not None:
                params["offset"] = offset
            r = requests.get(f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates", params=params, timeout=35)
            data = r.json()
            if not data.get("ok"):
                log.warning("Telegram getUpdates: %s", data.get("description", r.status_code))
                stop.wait(30)                    # vd đang đặt webhook hoặc có chương trình khác dùng chung token
                continue
            for update in data["result"]:
                offset = update["update_id"] + 1
                try:
                    handle_update(update)
                except Exception:
                    log.exception("Lỗi khi xử lý nút bấm Telegram")
        except Exception as e:
            log.warning("Telegram getUpdates lỗi: %s", _redact(f"{type(e).__name__}: {e}"))
            stop.wait(5)


def start() -> threading.Event | None:
    """Bật luồng nhận nút bấm nếu đã cấu hình Telegram. Trả về Event để dừng (None nếu không bật)."""
    if not telegram_configured():
        return None
    stop = threading.Event()
    threading.Thread(target=_run, args=(stop,), name="telegram-bot", daemon=True).start()
    log.info("Đã bật nhận nút bấm Duyệt / Từ chối từ Telegram")
    return stop
