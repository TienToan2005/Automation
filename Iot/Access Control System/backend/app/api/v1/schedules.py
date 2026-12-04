from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...models import AccessSchedule, User
from ...schemas.schedule import ScheduleCreate, ScheduleOut
from ...services.audit import audit
from ..deps import require_admin

router = APIRouter(tags=["schedules"])


def _describe(r: AccessSchedule) -> str:
    names = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    days = " ".join(names[int(d)] for d in r.weekdays.split(","))
    return f"{days} {r.start_time}-{r.end_time}" + (f" từ {r.valid_from}" if r.valid_from else "") + (f" đến {r.valid_to}" if r.valid_to else "")


@router.get("/schedules", response_model=list[ScheduleOut])
def list_schedules(user_id: int | None = None, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Không có user_id: lịch chung."""
    where = AccessSchedule.user_id.is_(None) if user_id is None else AccessSchedule.user_id == user_id
    return db.query(AccessSchedule).filter(where).order_by(AccessSchedule.id).all()


@router.post("/schedules", response_model=ScheduleOut, status_code=201)
def add_schedule(body: ScheduleCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = None
    if body.user_id is not None:
        target = db.get(User, body.user_id)
        if not target:
            raise HTTPException(404, "Không tìm thấy người dùng")
    data = body.model_dump()
    data["weekdays"] = ",".join(str(d) for d in body.weekdays)
    rule = AccessSchedule(**data)
    db.add(rule)
    who = target.student_id if target else None
    audit(db, admin, f"Thêm lịch ra vào {'riêng' if target else 'chung'}: {_describe(rule)}", who)
    db.commit()
    return rule


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rule = db.get(AccessSchedule, schedule_id)
    if not rule:
        raise HTTPException(404, "Không tìm thấy lịch")
    target = db.get(User, rule.user_id) if rule.user_id else None
    audit(db, admin, f"Xóa lịch ra vào {'riêng' if target else 'chung'}: {_describe(rule)}", target.student_id if target else None)
    db.delete(rule)
    db.commit()
    return {"status": "ok"}
