from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from .common import UTCDateTime


# ---------- Luồng 1: ESP32 quẹt thẻ ----------
class CardScan(BaseModel):
    device_id: str
    uid: str
    timestamp: str | None = None


# ---------- Luồng 3: AI Service báo kết quả ----------
class Liveness(BaseModel):
    passed: bool = False
    pad_score: float | None = None
    challenge_type: str | None = None


class VerifyEvent(BaseModel):
    camera_id: str = ""
    student_id: str
    confidence_score: float = 0.0
    timestamp: str | None = None
    session_id: str
    result: str
    reason: str = ""
    liveness: Liveness = Field(default_factory=Liveness)
    duration_ms: int = 0
    snapshot_jpeg_base64: str | None = None


class ExitEvent(BaseModel):
    device_id: str = ""


class PinEntry(BaseModel):
    pin: str


class SessionStatus(BaseModel):
    """ESP32 poll để biết phiên quét mặt đã xong chưa (kèm gợi ý hiển thị OLED)."""
    status: str                       # pending | granted | denied | timeout | cancelled
    reason: str = ""
    hint: str = ""
    challenge_type: str = ""          # turn_left | turn_right | blink
    challenge_text: str = ""
    time_left: int = 0
    approval: str = ""                 # pending | approved | rejected (chỉ có khi quẹt ngoài lịch)


# ---------- Nhật ký / cảnh báo ----------
class AccessLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: UTCDateTime
    event: str
    student_id: str | None
    result: str
    reason: str
    session_id: str | None
    confidence: float | None
    pad_score: float | None
    device: str
    note: str
    snapshot: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def snapshot_url(self) -> str | None:
        return f"/api/v1/snapshots/{self.snapshot}" if self.snapshot else None


class AccessLogPage(BaseModel):
    total: int
    items: list[AccessLogOut]


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: UTCDateTime
    level: str
    reason: str
    student_id: str | None
    message: str
    resolved: bool
    resolved_by: str | None
    resolved_at: UTCDateTime | None
    resolution_note: str
    snapshot: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def snapshot_url(self) -> str | None:
        return f"/api/v1/snapshots/{self.snapshot}" if self.snapshot else None


class ResolveBody(BaseModel):
    note: str = Field(default="", max_length=300)     # ghi chú xử lý (tùy chọn)


class ApprovalOut(BaseModel):
    """Một yêu cầu quẹt thẻ ngoài lịch đang chờ admin duyệt."""
    session_id: str
    student_id: str
    full_name: str
    device_id: str
    started_at: UTCDateTime
    expires_at: UTCDateTime
    seconds_left: int


class ApproveBody(BaseModel):
    """Duyệt: chỉ lần này (once) | N giờ kể từ bây giờ (hours) | tới hết ngày hôm nay theo giờ địa phương (day)."""
    scope: Literal["once", "hours", "day"] = "once"
    hours: int = Field(default=2, ge=1, le=24)


class GrantOut(BaseModel):
    id: int
    student_id: str
    full_name: str
    expires_at: UTCDateTime
    minutes_left: int
    granted_by: str
