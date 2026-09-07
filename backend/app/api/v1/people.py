from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import get_current_user
from app.models import Machine, User
from app.schemas.auth import PersonPublic
from app.schemas.machine import MachinePublic

router = APIRouter(prefix="/people", tags=["people"])


@router.get("/{user_id}", response_model=PersonPublic)
def get_person(
    user_id: UUID,
    db: Session = Depends(get_db),
    viewer: User = Depends(get_current_user),
) -> PersonPublic:
    person = db.get(User, user_id)
    if person is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到这个人")

    stmt = (
        select(Machine)
        .options(joinedload(Machine.owner), selectinload(Machine.availability_windows))
        .where(Machine.owner_id == person.id)
        .order_by(Machine.created_at.desc())
    )
    if viewer.id != person.id:
        stmt = stmt.where(Machine.is_active.is_(True))
    machines = list(db.scalars(stmt).unique())
    listed = [
        MachinePublic.model_validate(item).model_copy(
            update={"how_to_connect": None, "owner": item.owner}
        )
        for item in machines
    ]
    profile = PersonPublic.model_validate(person)
    return profile.model_copy(update={"machines": listed})
