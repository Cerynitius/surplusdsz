import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_admin_user
from app.models import Invite, User
from app.schemas.invite import InviteCreate, InvitePublic

router = APIRouter()


@router.get("", response_model=list[InvitePublic])
def list_invites(
    _admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> list[Invite]:
    return list(db.scalars(select(Invite).order_by(Invite.created_at.desc())))


@router.post("", response_model=InvitePublic, status_code=201)
def create_invite(
    body: InviteCreate,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> Invite:
    code = (body.code or "").strip() or secrets.token_urlsafe(8).upper().replace("-", "")[:12]
    invite = Invite(
        code=code,
        created_by=admin.id,
        expires_at=body.expires_at,
        created_at=datetime.now(timezone.utc),
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    return invite
