from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ...core.config import settings
from ...core.database import get_db
from ...core.hardening import client_ip, is_https, login_guard
from ...core.security import create_access_token, hash_password, verify_password
from ...models import User
from ...schemas.auth import LoginRequest, PasswordChange
from ...schemas.user import SelfPinBody, UserOut
from ...services import user_service
from ..deps import current_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip, account = client_ip(request), body.student_id.strip()
    wait = login_guard.retry_after(ip, account)
    if wait:
        raise HTTPException(429, f"Đăng nhập sai quá nhiều lần, thử lại sau {wait // 60 + 1} phút", headers={"Retry-After": str(wait)})
    user = db.query(User).filter(User.student_id == account).first()
    if not user or not verify_password(body.password, user.password_hash):
        login_guard.fail(ip, account)
        raise HTTPException(401, "Sai mã sinh viên hoặc mật khẩu")
    login_guard.success(ip, account)
    if not user.is_active:
        raise HTTPException(403, "Tài khoản đã bị khóa")
    token = create_access_token(user.student_id, user.role)
    # Qua tunnel / proxy HTTPS (Cloudflare...) cookie chỉ được gửi lại qua HTTPS; trong mạng lab (http) vẫn dùng bình thường
    https = settings.cookie_secure or is_https(request)      # Cloudflare báo giao thức của khách qua CF-Visitor / X-Forwarded-Proto
    response.set_cookie("access_token", token, httponly=True, samesite="lax", secure=https, max_age=settings.token_ttl_hours * 3600)
    return {"access_token": token, "user": UserOut.model_validate(user)}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("access_token")
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/me/pin")
def set_own_pin(body: SelfPinBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "Mật khẩu không đúng")
    user_service.set_pin(db, user, user, body.pin)
    return {"status": "ok"}


@router.post("/me/password")
def change_password(body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.old_password, user.password_hash):
        raise HTTPException(400, "Mật khẩu cũ không đúng")
    if len(body.new_password) < 6:
        raise HTTPException(400, "Mật khẩu mới tối thiểu 6 ký tự")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"status": "ok"}
