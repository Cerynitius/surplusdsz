import logging
import smtplib
import threading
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


def _send_async(to: str, subject: str, body: str) -> None:
    """Mail in the background (callers hold the metering lock). No-op until SMTP is configured."""
    settings = get_settings()
    sender = settings.smtp_from or settings.smtp_user
    if not settings.smtp_host or not sender or not to:
        logger.info("skip email %r: SMTP not configured", subject)
        return
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = subject, sender, to
    message.set_content(body)

    def run():
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                if settings.smtp_starttls:
                    smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(message)
            logger.info("email sent to %s: %s", to, subject)
        except OSError:
            logger.exception("email failed: %s", subject)

    threading.Thread(target=run, daemon=True, name="mail").start()


def node_status_changed(machine: Machine, owner: User | None, down: bool) -> None:
    """Tell the machine owner that its node agent stopped answering, or is back."""
    if owner is None or not owner.notify_by_email:
        return
    url = f"{get_settings().public_app_url.rstrip('/')}/machines/{machine.id}"
    since = _fmt(machine.node_down_since) if machine.node_down_since else "?"
    if down:
        subject = f"[surplusdsz] {machine.name} 的节点程序连不上"
        body = (f"「{machine.name}」的节点程序从 {since} 起连不上：{machine.node_error or '未知原因'}。\n"
                f"这段时间开不了、停不了实例，页面上也看不到实例状态。\n"
                f"在机器上看：systemctl status surplus-node\n\n{url}\n")
    else:
        subject = f"[surplusdsz] {machine.name} 的节点程序恢复了"
        body = f"「{machine.name}」的节点程序从 {since} 起连不上，现在已经恢复。\n\n{url}\n"
    _send_async(owner.email, subject, body)
