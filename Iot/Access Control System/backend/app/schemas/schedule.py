from datetime import date

from pydantic import BaseModel, Field, field_validator, model_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class ScheduleCreate(BaseModel):
    user_id: int | None = None
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_time: str = Field(pattern=HHMM)
    end_time: str = Field(pattern=HHMM)
    valid_from: date | None = None
    valid_to: date | None = None

    @field_validator("weekdays")
    @classmethod
    def _days(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("Thứ trong tuần phải từ 0 (thứ Hai) tới 6 (Chủ nhật)")
        return sorted(set(v))

    @model_validator(mode="after")
    def _ranges(self):
        if self.start_time == self.end_time:
            raise ValueError("Giờ bắt đầu và kết thúc không được trùng nhau")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("Ngày kết thúc phải sau ngày bắt đầu")
        return self


class ScheduleOut(BaseModel):
    id: int
    user_id: int | None
    weekdays: list[int]
    start_time: str
    end_time: str
    valid_from: date | None
    valid_to: date | None

    @field_validator("weekdays", mode="before")
    @classmethod
    def _split(cls, v):
        return [int(x) for x in v.split(",")] if isinstance(v, str) else v

    model_config = {"from_attributes": True}
