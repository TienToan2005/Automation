from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.clock import utcnow
from ..core.database import Base


class AccessSchedule(Base):
    """Một khung giờ được phép ra vào. user_id trống = lịch chung cho mọi sinh viên."""
    __tablename__ = "access_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    weekdays: Mapped[str] = mapped_column(String(13))                    # "0,1,2": 0 = thứ Hai ... 6 = Chủ nhật
    start_time: Mapped[str] = mapped_column(String(5))                   # "HH:MM" giờ địa phương
    end_time: Mapped[str] = mapped_column(String(5))                     # nhỏ hơn start_time = ca qua đêm
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)   # tính cả ngày này
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
