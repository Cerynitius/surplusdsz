import logging
import smtplib
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.models import Booking, Machine, User

logger = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _fmt(dt) -> str:
    local = dt.astimezone(SHANGHAI) if dt.tzinfo else dt.replace(tzinfo=SHANGHAI)
    return local.strftime("%Y-%m-%d %H:%M")


def notify_owner_new_booking(booking: Booking, machine: Machine, renter: User, owner: User) -> None:
    """Send the host a mail when someone books. No-op until SMTP is configured."""
    if not owner.notify_by_email:
        return
    settings = get_settings()
    if not settings.smtp_host:
        logger.info("skip booking email: SMTP_HOST is empty")
        return

    inbox = f"{settings.public_app_url.rstrip('/')}/me/inbox"
    when = f"{_fmt(booking.start_at)} – {_fmt(booking.end_at)}"
    if booking.status == "approved":
        subject = f"[surplusdsz] {renter.display_name} 预约了 {machine.name}（已自动通过）"
        body = (
            f"{renter.display_name} 预约了你的「{machine.name}」。\n"
            f"时段：{when}\n"
            f"备注：{booking.note or '（无）'}\n"
            f"这台机器开了自动通过，时段已经占用。\n\n"
            f"查看：{inbox}\n"
        )
    else:
        subject = f"[surplusdsz] {renter.display_name} 报备了 {machine.name}，等你批"
        body = (
            f"{renter.display_name} 想约你的「{machine.name}」。\n"
            f"时段：{when}\n"
            f"备注：{booking.note or '（无）'}\n"
            f"请到站里批准或拒绝：{inbox}\n"
        )

    sender = settings.smtp_from or settings.smtp_user
    if not sender:
        logger.warning("skip booking email: SMTP_FROM / SMTP_USER missing")
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = owner.email
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
        logger.info("booking email sent to %s", owner.email)
    except OSError:
        logger.exception("booking email failed")
