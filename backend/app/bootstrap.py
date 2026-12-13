from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Announcement, AvailabilityWindow, Invite, Machine, User
from app.security import hash_password

DEMO_WINDOWS_NIGHTS = [
    {"weekday": weekday, "start_time": "22:00", "end_time": "08:00"}
    for weekday in range(5)
] + [
    {"weekday": 5, "start_time": "00:00", "end_time": "00:00"},
    {"weekday": 6, "start_time": "00:00", "end_time": "00:00"},
]

DEMO_MACHINES = [
    {
        "name": "宿舍编译机",
        "kind": "cpu",
        "cpu_model": "AMD Ryzen 9 5900X",
        "cpu_cores": 12,
        "memory_gb": 64,
        "location": "西区宿舍",
        "disk": "2TB NVMe",
        "os_name": "Ubuntu 24.04",
        "notes": "没有独立 GPU。适合预处理、编译、多核 CPU 实验。",
        "how_to_connect": "批准后微信说一声。校园网 SSH：ubuntu@10.0.0.12，端口 22。",
        "auto_approve": False,
        "has_python": True,
        "has_conda": True,
        "windows": DEMO_WINDOWS_NIGHTS,
    },
    {
        "name": "实验室 3090",
        "kind": "gpu",
        "cpu_model": "Intel i5-10400",
        "cpu_cores": 6,
        "memory_gb": 32,
        "gpu_model": "RTX 3090",
        "gpu_count": 1,
        "location": "AI 实验室",
        "disk": "1TB NVMe",
        "os_name": "Ubuntu 22.04",
        "notes": "卖点是卡。CPU 偏弱，别指望在这台机上编译大工程。",
        "how_to_connect": "实验室内网 ssh lab@192.168.1.40。需要先找机主开门禁。",
        "auto_approve": True,
        "cuda_version": "12.1",
        "has_python": True,
        "has_conda": True,
        "has_cuda": True,
        "windows": [
            {"weekday": weekday, "start_time": "20:00", "end_time": "08:00"}
            for weekday in range(7)
        ],
    },
    {
        "name": "工位工作站",
        "kind": "mixed",
        "cpu_model": "Ryzen 9 7950X",
        "cpu_cores": 16,
        "memory_gb": 128,
        "gpu_model": "RTX 4090",
        "gpu_count": 1,
        "location": "教研室工位",
        "disk": "4TB NVMe",
        "os_name": "Arch Linux",
        "notes": "CPU 和 GPU 都够用，可以当完整工作站。工作日白天自己用，晚上可约。",
        "how_to_connect": "tailscale ssh andrew@workstation",
        "auto_approve": False,
        "cuda_version": "12.4",
        "has_python": True,
        "has_conda": True,
        "has_cuda": True,
        "windows": [
            {"weekday": weekday, "start_time": "22:00", "end_time": "07:00"}
            for weekday in range(5)
        ],
    },
]


USER_PROFILE_COLUMNS = (
    ("bio", "TEXT"),
    ("contact_email", "VARCHAR(255)"),
    ("wechat", "VARCHAR(80)"),
    ("wechat_group_nick", "VARCHAR(80)"),
    ("contact_other", "TEXT"),
    ("notify_by_email", "BOOLEAN NOT NULL DEFAULT 1"),
    ("credits", "FLOAT NOT NULL DEFAULT 0"),
    ("ssh_pubkeys", "TEXT"),
    ("password_changed_at", "DATETIME"),
    ("disabled", "BOOLEAN NOT NULL DEFAULT 0"),
    ("is_handler", "BOOLEAN NOT NULL DEFAULT 0"),
)

WINDOW_COLUMNS = (("repeat", "VARCHAR(16) NOT NULL DEFAULT 'weekly'"),)
BOOKING_COLUMNS = (("series_id", "CHAR(36)"), ("decision_note", "TEXT"))
INSTANCE_COLUMNS = (("visibility", "VARCHAR(10) NOT NULL DEFAULT 'private'"), ("stop_at", "DATETIME"))

MACHINE_SPEC_COLUMNS = (
    ("bookable", "BOOLEAN NOT NULL DEFAULT 1"),
    ("admin_disabled", "BOOLEAN NOT NULL DEFAULT 0"),
    ("cuda_version", "VARCHAR(40)"),
    ("is_vps", "BOOLEAN NOT NULL DEFAULT 0"),
    ("has_python", "BOOLEAN NOT NULL DEFAULT 0"),
    ("has_conda", "BOOLEAN NOT NULL DEFAULT 0"),
    ("has_cuda", "BOOLEAN NOT NULL DEFAULT 0"),
    ("on_demand", "BOOLEAN NOT NULL DEFAULT 0"),
    ("node_url", "VARCHAR(255)"),
    ("node_token", "VARCHAR(255)"),
    ("connect_hosts", "VARCHAR(255)"),
    ("price_cpu", "FLOAT NOT NULL DEFAULT 0.02"),
    ("price_mem", "FLOAT NOT NULL DEFAULT 0.005"),
    ("price_gpu", "FLOAT NOT NULL DEFAULT 1.0"),
    ("node_down_since", "DATETIME"),
    ("node_error", "VARCHAR(300)"),
    ("node_alerted", "BOOLEAN NOT NULL DEFAULT 0"),
)

BEGINNER_GUIDE = """本站用于预约闲置算力。同一账号既可上架机器，亦可预约他人机器。

使用说明：
1. 在目录中选择机器，查看周历或月历后提交预约。可按每日或每周重复固定时段。
2. 默认需机主确认。若该时段已有待审申请，仍可提交并进入排队；先到先得，仅当前序申请未通过时才会处理后续申请。
3. 预约通过后，按机主提供的连接方式使用。
4. 请在个人资料中填写联系方式，便于沟通。
"""


def _add_columns(engine: Engine, table: str, columns: tuple[tuple[str, str], ...]) -> None:
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
            for name, spec in columns:
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {spec}"))
            return
        for name, spec in columns:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {spec}"))


def ensure_user_profile_columns(engine: Engine) -> None:
    """create_all will not add columns to existing tables."""
    _add_columns(engine, "users", USER_PROFILE_COLUMNS)
    _add_columns(engine, "availability_windows", WINDOW_COLUMNS)
    _add_columns(engine, "bookings", BOOKING_COLUMNS)
    _add_columns(engine, "machines", MACHINE_SPEC_COLUMNS)
    _add_columns(engine, "instances", INSTANCE_COLUMNS)


def ensure_overlap_constraint(engine: Engine) -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
        conn.execute(text("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_no_overlap"))
        conn.execute(
            text(
                """
                ALTER TABLE bookings ADD CONSTRAINT bookings_no_overlap
                EXCLUDE USING gist (
                  machine_id WITH =,
                  tstzrange(start_at, end_at, '[)') WITH &&
                ) WHERE (status = 'approved');
                """
            )
        )


def bootstrap(db: Session) -> None:
    settings = get_settings()
    admin = db.scalars(select(User).where(User.email == settings.bootstrap_admin_email)).first()
    if admin is None:
        admin = User(
            email=settings.bootstrap_admin_email,
            display_name="管理员",
            hashed_password=hash_password(settings.bootstrap_admin_password),
            is_admin=True,
        )
        db.add(admin)
        db.flush()

    existing_codes = set(db.scalars(select(Invite.code)))
    for code in settings.bootstrap_invite_code_list:
        if code not in existing_codes:
            db.add(
                Invite(
                    code=code,
                    created_by=admin.id,
                    created_at=datetime.now(timezone.utc),
                )
            )

    if settings.bootstrap_demo and db.scalars(select(Machine).limit(1)).first() is None:
        for spec in DEMO_MACHINES:
            payload = dict(spec)
            windows = payload.pop("windows")
            machine = Machine(owner_id=admin.id, **payload)
            db.add(machine)
            db.flush()
            for window in windows:
                db.add(AvailabilityWindow(machine_id=machine.id, timezone=machine.timezone, **window))

    for spec in DEMO_MACHINES:
        machine = db.scalars(select(Machine).where(Machine.name == spec["name"])).first()
        if machine is None:
            continue
        if machine.has_python or machine.has_conda or machine.has_cuda or machine.cuda_version or machine.is_vps:
            continue
        for key in ("cuda_version", "is_vps", "has_python", "has_conda", "has_cuda"):
            if key in spec:
                setattr(machine, key, spec[key])

    if db.scalars(select(Announcement).limit(1)).first() is None:
        db.add(
            Announcement(
                title="新手介绍",
                body=BEGINNER_GUIDE.strip(),
                pinned=True,
                author_id=admin.id,
            )
        )

    db.commit()
