from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import Invite, User
from app.schemas.auth import LoginRequest, PasswordChange, ProfileUpdate, RegisterRequest, TokenResponse, UserPublic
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


def _password(body, purpose: str, enc=None, plain=None) -> str:
    if body is not None:
        enc, plain = body.enc, body.password
    if enc is not None:
        return login_crypto.open_password(enc.model_dump(), purpose)
    if plain is None:
        raise HTTPException(status_code=422, detail="缺少密码")
    if get_settings().require_encrypted_password:
        raise HTTPException(status_code=400, detail="密码必须加密后提交，请刷新页面")
    return plain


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
    if email.endswith("@surplus.local"):
        raise HTTPException(status_code=422, detail="这个邮箱域名保留给平台账号")
    if db.scalars(select(User).where(User.email == email)).first():
        raise HTTPException(status_code=422, detail="该邮箱已注册")
    check_display_name(db, body.display_name, None)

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


RESERVED_NAMES = {"管理员", "运维助手", "admin", "administrator", "系统", "system", "surplusdsz"}


def check_display_name(db: Session, name: str, user: User | None) -> None:
    """Nobody but the account itself may look like an admin or the ops assistant."""
    n = (name or "").strip().casefold()
    if user is not None and user.is_admin:
        return
    if n in {x.casefold() for x in RESERVED_NAMES}:
        raise HTTPException(status_code=422, detail="这个昵称保留给管理员和平台账号")
    staff = db.scalars(select(User).where((User.is_admin.is_(True)) | (User.email.like("%@surplus.local")))).all()
    if any(u.display_name.strip().casefold() == n and (user is None or u.id != user.id) for u in staff):
        raise HTTPException(status_code=422, detail="这个昵称和管理员重名")


# compared against when the email is unknown, so both cases take one bcrypt check
_DUMMY_HASH = hash_password("surplus-no-such-user")


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip, email = ratelimit.client_ip(request), body.email.lower()
    ratelimit.check("login", ip=ip)
    ratelimit.check("login_fail", ip=ip, email=email, email_ip=f"{email}|{ip}")
    ratelimit.hit("login", ip=ip)
    user = db.scalars(select(User).where(User.email == email)).first()
    password = _password(body, "login")
    ok = verify_password(password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not ok:
        ratelimit.hit("login_fail", ip=ip, email=email, email_ip=f"{email}|{ip}")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误")
    if user.disabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被管理员停用")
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
    if "display_name" in data:
        check_display_name(db, data["display_name"], user)
    for key, value in data.items():
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return user


@router.post("/me/password", response_model=TokenResponse)
def change_password(
    body: PasswordChange,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Needs the current password. Every other login of this account is signed out;
    the answer carries a fresh token for this browser."""
    ip = ratelimit.client_ip(request)
    ratelimit.check("login_fail", ip=ip, email=user.email)
    old = _password(None, "pw_old", body.old_enc, body.old_password)
    new = _password(None, "pw_new", body.new_enc, body.new_password)
    if not verify_password(old, user.hashed_password):
        ratelimit.hit("login_fail", ip=ip, email=user.email)
        raise HTTPException(status_code=422, detail="当前密码不对")
    if not 8 <= len(new) <= 128:
        raise HTTPException(status_code=422, detail="新密码 8 到 128 位")
    if new == old:
        raise HTTPException(status_code=422, detail="新密码和当前密码一样")
    user.hashed_password = hash_password(new)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    return TokenResponse(access_token=create_access_token(user.id))
