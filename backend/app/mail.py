"""Письма со ссылками для пароля и почты; сбой почты не раскрывается клиенту."""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode

from app.config import get_settings

logger = logging.getLogger(__name__)
SUBJECTS = {
    "password_reset": ("Восстановление пароля MemSearch", "задать новый пароль", "reset-password"),
    "email_setup": ("Подтверждение почты MemSearch", "подтвердить почту", "confirm-email"),
}


def send_link(purpose: str, recipient: str, token: str) -> None:
    settings = get_settings()
    subject, action, page = SUBJECTS[purpose]
    # Часть после # остаётся в браузере и не попадает в журналы сервера.
    link = f"{settings.public_url.rstrip('/')}/{page}#{urlencode({'token': token})}"
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.smtp_from, recipient, subject
    message.set_content(
        f"Чтобы {action}, откройте ссылку:\n\n{link}\n\nСсылка действует 30 минут.\n"
        "Если вы этого не запрашивали, проигнорируйте письмо."
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                if not settings.smtp_starttls:
                    logger.error("SMTP authentication requires STARTTLS")
                    return
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("Email delivery failed (%s)", type(exc).__name__)
