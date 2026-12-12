from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import Invite, User
from app.schemas.auth import LoginRequest, ProfileUpdate, RegisterRequest, TokenResponse, UserPublic
from app import login_crypto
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
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalars(select(User).where(User.email == email)).first():
        raise HTTPException(status_code=422, detail="该邮箱已注册")

    password = _password(body, "register")
    if not 8 <= len(password) <= 128:
        raise HTTPException(status_code=422, detail="密码 8 到 128 位")
    invite = _invite_usable(
        db.scalars(select(Invite).where(Invite.code == body.invite_code.strip())).first()
    )

    user = User(
        email=email,
        display_name=body.display_name.strip(),
        hashed_password=hash_password(password),
        is_admin=False,
    )
    db.add(user)
    db.flush()
    invite.used_by = user.id
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalars(select(User).where(User.email == body.email.lower())).first()
    password = _password(body, "login")
    if user is None or not verify_password(password, user.hashed_password):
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
    for key, value in data.items():
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return user
