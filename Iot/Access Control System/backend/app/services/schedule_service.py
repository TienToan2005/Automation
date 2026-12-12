"""Quyền ra vào theo lịch.

Người có lịch riêng thì chỉ xét lịch riêng; không có thì xét lịch chung; không có lịch nào thì vào được mọi lúc (như trước).
Admin không bị giới hạn. Giờ trong luật là giờ địa phương (settings.tz_offset_hours).
"""
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..core.clock import utcnow
from ..core.config import settings
from ..models import AccessGrant, AccessSchedule, User

now_utc = utcnow        # tách ra để test đặt được "bây giờ"


def matches(rule: AccessSchedule, utc: datetime) -> bool:
    local = utc.replace(tzinfo=None) + timedelta(hours=settings.tz_offset_hours)
    hhmm = local.strftime("%H:%M")
    day = local.date()
    if rule.start_time < rule.end_time:
        if not rule.start_time <= hhmm < rule.end_time:
            return False
    elif hhmm < rule.end_time:              # phần rạng sáng của ca qua đêm: tính theo ngày BẮT ĐẦU ca
        day -= timedelta(days=1)
    elif hhmm < rule.start_time:
        return False
    if str(day.weekday()) not in rule.weekdays.split(","):
        return False
    return not (rule.valid_from and day < rule.valid_from) and not (rule.valid_to and day > rule.valid_to)


def is_allowed(db: Session, user: User) -> bool:
    if user.is_admin:
        return True
    if db.query(AccessGrant.id).filter(AccessGrant.student_id == user.student_id, AccessGrant.expires_at > now_utc()).first():
        return True                          # admin đã duyệt cho vào ngoài lịch tới một thời điểm (duyệt theo giờ / cả ngày)
    rules = db.query(AccessSchedule).filter(AccessSchedule.user_id == user.id).all()
    rules = rules or db.query(AccessSchedule).filter(AccessSchedule.user_id.is_(None)).all()
    if not rules:
        return True
    now = now_utc()
    return any(matches(r, now) for r in rules)
