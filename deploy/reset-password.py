#!/usr/bin/env python3
"""Admin: give a member a new random password (for a forgotten one).

    sudo /opt/surplus/api-venv/bin/python /opt/surplus/bin/reset-password.py someone@example.com

Prints the new password once; every login of that account is signed out.
Tell the member to change it on the 个人资料 page."""

import os
import secrets
import sys
from datetime import datetime, timezone

ENV = "/etc/surplus-api.env"
for line in open(ENV):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"'))
sys.path.insert(0, "/opt/surplus/api")

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402

if len(sys.argv) != 2:
    sys.exit(__doc__)
db = SessionLocal()
user = db.scalars(select(User).where(User.email == sys.argv[1].strip().lower())).first()
if user is None:
    sys.exit(f"没有这个邮箱的账号：{sys.argv[1]}")
password = secrets.token_urlsafe(12)
user.hashed_password = hash_password(password)
user.password_changed_at = datetime.now(timezone.utc).replace(microsecond=0)
db.commit()
print(f"{user.display_name} <{user.email}> 的新密码：{password}")
