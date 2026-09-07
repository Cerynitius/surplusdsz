from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_admin_user, get_current_user
from app.models import Announcement, User
from app.schemas.announcement import AnnouncementCreate, AnnouncementPublic, AnnouncementUpdate

router = APIRouter(prefix="/announcements", tags=["announcements"])


def _ordered(db: Session):
    return list(
        db.scalars(
            select(Announcement).order_by(Announcement.pinned.desc(), Announcement.created_at.desc())
        )
    )


@router.get("", response_model=list[AnnouncementPublic])
def list_announcements(
    limit: int | None = Query(default=None, ge=1, le=50),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Announcement]:
    rows = _ordered(db)
    return rows[:limit] if limit else rows


@router.get("/{announcement_id}", response_model=AnnouncementPublic)
def get_announcement(
    announcement_id: UUID,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Announcement:
    item = db.get(Announcement, announcement_id)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到该公告")
    return item


@router.post("", response_model=AnnouncementPublic, status_code=201)
def create_announcement(
    body: AnnouncementCreate,
    admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> Announcement:
    item = Announcement(author_id=admin.id, **body.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.patch("/{announcement_id}", response_model=AnnouncementPublic)
def update_announcement(
    announcement_id: UUID,
    body: AnnouncementUpdate,
    _admin: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
) -> Announcement:
    item = db.get(Announcement, announcement_id)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到该公告")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item
