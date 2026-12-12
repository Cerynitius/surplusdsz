from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import Invite, User
from app.schemas.auth import LoginRequest, ProfileUpdate, RegisterRequest, TokenResponse, UserPublic
from app import login_crypto, ratelimit
from app.config import get_settings
from app.security import create_access_token, hash_password, verify_password

router = APIRouter()


def _invite_usable(invite: Invite | None) -> Invite:
    if invite is None:
        raise HTTPException(status_code=422, detail="邀请码无效")
    if invite.used_by is not None:
        raise HTTPException(status_code=422, detail="邀请码已被使用")
    if invite.expires_at is not None:
        expires = invite.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="邀请码已过期")
    return invite


def _password(body, purpose: str) -> str:
    if body.enc is not None:
        return login_crypto.open_password(body.enc.model_dump(), purpose)
    if body.password is None:
        raise HTTPException(status_code=422, detail="缺少密码")
    if get_settings().require_encrypted_password:
        raise HTTPException(status_code=400, detail="密码必须加密后提交，请刷新页面")
    return body.password


@router.get("/pubkey")
def pubkey():
    """Public key the browser encrypts passwords with."""
    return login_crypto.public_info()


@router.post("/register", response_model=TokenResponse)
def register(body: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    ip = ratelimit.client_ip(request)
    ratelimit.check("register", ip=ip)
    ratelimit.check("register_fail", ip=ip)
    ratelimit.hit("register", ip=ip)
    email = body.email.lower()
    # the invite code first: without one, nobody learns which emails are registered
    try:
        invite = _invite_usable(
            db.scalars(select(Invite).where(Invite.code == body.invite_code.strip())).first()
        )
    except HTTPException:
        ratelimit.hit("register_fail", ip=ip)
        raise
    if db.scalars(select(User).where(User.email == email)).first():
        raise HTTPException(status_code=422, detail="该邮箱已注册")

    password = _password(body, "register")
    if not 8 <= len(password) <= 128:
        raise HTTPException(status_code=422, detail="密码 8 到 128 位")

    user = User(
        email=email,
        display_name=body.display_name.strip(),
        hashed_password=hash_password(password),
        is_admin=False,
    )
    db.add(user)
    db.flush()
    # claim the code atomically: two registrations racing on one code cannot both win
    claimed = db.execute(update(Invite).where(Invite.id == invite.id, Invite.used_by.is_(None))
                         .values(used_by=user.id)).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=422, detail="邀请码已被使用")
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user.id))


# compared against when the email is unknown, so both cases take one bcrypt check
_DUMMY_HASH = hash_password("surplus-no-such-user")


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip, email = ratelimit.client_ip(request), body.email.lower()
    ratelimit.check("login", ip=ip)
    ratelimit.check("login_fail", ip=ip, email=email)
    ratelimit.hit("login", ip=ip)
    user = db.scalars(select(User).where(User.email == email)).first()
    password = _password(body, "login")
    ok = verify_password(password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not ok:
        ratelimit.hit("login_fail", ip=ip, email=email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误")
    return TokenResponse(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserPublic)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserPublic)
def update_me(
    body: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = body.model_dump(exclude_unset=True)
    if "display_name" in data and not (data["display_name"] or "").strip():
        raise HTTPException(status_code=422, detail="昵称不能为空")
    for key, value in data.items():
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return user
