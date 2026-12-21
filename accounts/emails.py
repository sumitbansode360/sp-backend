import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

logger = logging.getLogger(__name__)


def send_password_reset_email(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = f"{settings.FRONTEND_URL}/reset-password/{uid}/{token}"
    message = (
        f"Hello {user.first_name or user.username},\n\n"
        "We received a request to reset your SP Master password.\n"
        f"Reset it using this link:\n\n{link}\n\n"
        "If you did not request this, you can ignore this email.\n"
    )
    try:
        send_mail("Reset your password", message,
                  settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:
        # Never reveal to the caller whether the address exists
        logger.exception("Password reset email failed for user id %s", user.pk)
