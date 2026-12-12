from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.bootstrap import bootstrap, ensure_overlap_constraint, ensure_user_profile_columns
from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.services import metering
from app import models as _models  # noqa: F401  register metadata


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_user_profile_columns(engine)
    ensure_overlap_constraint(engine)
    db = SessionLocal()
    try:
        bootstrap(db)
    finally:
        db.close()
    stop_metering = metering.start_background()
    yield
    stop_metering.set()


settings = get_settings()
# with the built-in secret anyone can sign a login token for any user: only for local development
if settings.jwt_secret == "dev-change-me" and not settings.public_app_url.startswith(("http://localhost", "http://127.0.0.1")):
    raise RuntimeError("JWT_SECRET is the built-in default; set a random one in the env file")
app = FastAPI(
    title="surplusdsz",
    description="校园熟人之间的闲置算力共享站",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
def health():
    return {"ok": True}
