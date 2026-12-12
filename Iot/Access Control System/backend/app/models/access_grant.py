from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.clock import utcnow
from ..core.database import Base


class AccessGrant(Base):
    """Admin cho phép MỘT người vào ngoài lịch tới hết `expires_at` (duyệt theo giờ hoặc cả ngày). Trong thời gian đó người này
    không bị hỏi duyệt nữa nhưng vẫn phải qua thẻ, PIN, khuôn mặt; thẻ bị thu hồi / khóa thì vẫn bị chặn như thường."""
    __tablename__ = "access_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    granted_by: Mapped[str] = mapped_column(String(64), default="")          # admin hoặc telegram:<tên>
    session_id: Mapped[str] = mapped_column(String(32), default="")          # yêu cầu duyệt đã sinh ra quyền này
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
