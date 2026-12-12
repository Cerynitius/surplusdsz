"""Images: the base images a machine offers and the images users save from their instances."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user
from app.models import Instance, Machine, User, UserImage
from app.schemas.instance import ImagePublic, ImageSaveIn
from app.services import node_client

router = APIRouter(tags=["images"])


def _public(img: UserImage) -> ImagePublic:
    return ImagePublic.model_validate(img).model_copy(update={"machine_name": img.machine.name})


def refresh(db: Session, imgs: list[UserImage]) -> None:
    """Pick up the result of saves still running on the node."""
    for img in imgs:
        if img.status != "saving":
            continue
        try:
            n = node_client.call(img.machine, "GET", f"/v1/images/{img.id}", timeout=10)
        except node_client.NodeError as e:
            if e.status == 404:
                img.status, img.error = "failed", "节点上没有这个镜像的记录"
            continue
        img.status, img.size_gb, img.error = n["status"], n.get("size_gb"), n.get("error")
    db.commit()


def usable_images(db: Session, machine: Machine, user: User) -> dict:
    """What `user` may start an instance from on `machine`."""
    try:
        node = node_client.call(machine, "GET", "/v1/images", timeout=30)
    except node_client.NodeError as e:
        raise HTTPException(e.status, e.detail)
    mine = db.scalars(select(UserImage).where(UserImage.user_id == user.id, UserImage.machine_id == machine.id,
                                              UserImage.deleted.is_(False))
                      .order_by(UserImage.created_at.desc())).all()
    refresh(db, mine)
    return {"default": node.get("default"), "base": node.get("base", []), "mine": [_public(i) for i in mine]}


def check_image(db: Session, machine: Machine, user: User, tag: str | None) -> None:
    """A new instance may use a base image of the machine or one of the user's ready images on it."""
    if not tag or tag.startswith("surplus/"):
        return                                   # base images: the node refuses ones it does not have
    img = db.scalars(select(UserImage).where(UserImage.tag == tag, UserImage.deleted.is_(False))).first()
    if not img or img.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能用自己保存的镜像")
    if img.machine_id != machine.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"这个镜像在 {img.machine.name} 上，只能在那台机器上开实例")
    if img.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "镜像还没保存好")


@router.get("/machines/{machine_id}/images")
def machine_images(machine_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = db.get(Machine, machine_id)
    if m is None or not m.is_active or not m.on_demand:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "这台机器没有开按量实例")
    return usable_images(db, m, user)


@router.get("/images", response_model=list[ImagePublic])
def my_images(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    imgs = db.scalars(select(UserImage).where(UserImage.user_id == user.id, UserImage.deleted.is_(False))
                      .order_by(UserImage.created_at.desc())).all()
    refresh(db, imgs)
    return [_public(i) for i in imgs]


@router.post("/instances/{iid}/images", response_model=ImagePublic, status_code=status.HTTP_201_CREATED)
def save_image(iid: UUID, body: ImageSaveIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    inst = db.get(Instance, iid)
    if not inst or inst.deleted or (inst.user_id != user.id and not user.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "实例不存在")
    count = len(db.scalars(select(UserImage.id).where(UserImage.user_id == inst.user_id,
                                                      UserImage.deleted.is_(False))).all())
    limit = get_settings().max_images_per_user
    if count >= limit:
        raise HTTPException(status.HTTP_409_CONFLICT, f"每人最多存 {limit} 个镜像，先删掉不用的")
    image_id = uuid4()
    try:
        n = node_client.call(inst.machine, "POST", "/v1/images",
                             {"id": str(image_id), "instance_id": str(inst.id)}, timeout=60)
    except node_client.NodeError as e:
        raise HTTPException(e.status, e.detail)
    img = UserImage(id=image_id, user_id=inst.user_id, machine_id=inst.machine_id, name=body.name, note=body.note,
                    tag=n["tag"], base_image=(inst.spec or {}).get("image"), source_instance_id=inst.id,
                    source_name=inst.name, status=n["status"])
    db.add(img)
    db.commit()
    db.refresh(img)
    return _public(img)


@router.delete("/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(image_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    img = db.get(UserImage, image_id)
    if not img or img.deleted or (img.user_id != user.id and not user.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "镜像不存在")
    try:
        node_client.call(img.machine, "DELETE", f"/v1/images/{img.id}", timeout=600)
    except node_client.NodeError as e:
        if e.status != 404:
            raise HTTPException(e.status, e.detail)
    img.deleted = True
    db.commit()
