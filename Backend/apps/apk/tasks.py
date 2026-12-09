from celery import shared_task
from django.utils import timezone

from apps.core.models.customuser import CustomUser


@shared_task
def clear_expired_apk_login_otps():
    return CustomUser.objects.filter(
        apk_login_otp__isnull=False,
        apk_login_otp_expires_at__lte=timezone.now(),
    ).update(
        apk_login_otp=None,
        apk_login_otp_expires_at=None,
        apk_login_uid=None,
        apk_login_force=False,
    )
