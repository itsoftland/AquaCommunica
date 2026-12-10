import logging
import secrets
import smtplib
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from rest_framework import status
from rest_framework.exceptions import APIException, AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.core.models.audit import AuditLog
from apps.core.utlis.audit import record_audit
from apps.core.utlis.responses import success_response

from ...serializers.auth import (
    ApkLoginOtpVerifySerializer,
    ApkLoginSerializer,
)
from apps.core.serializers.auth import LogoutSerializer


log_auth = logging.getLogger('aquacommunica.authlog')


class EmailDeliveryUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Unable to send the login verification code."
    default_code = "email_delivery_unavailable"


class ApkLoginView(APIView):
    """Login for the APK for all roles except super administrators."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ApkLoginSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        user = data["user"]
        if not data["otp_required"]:
            session = serializer.create_login_session(user)
            device_uid = data.get("uid")

            log_auth.info(
                "APK login successful without OTP | user_id=%s | "
                "email=%s | role=%s | device_uid=%s",
                user.id, user.email, user.role, device_uid,
            )
            record_audit(
                request,
                AuditLog.Action.LOGIN,
                user=user,
                instance=user,
                description=f"User {user.email} logged in (apk)",
                new_values={"device_uid": device_uid} if device_uid else None,
            )

            return success_response(
                "Login successful",
                {
                    "otp_required": False,
                    "user": {
                        "id": user.id,
                        "email": user.email,
                        "first_name": user.first_name,
                        "last_name": user.last_name,
                        "role": user.role,
                        "is_verified": user.is_verified,
                    },
                    "tokens": {
                        "refresh": session["refresh"],
                        "access": session["access"],
                    },
                },
            )

        if (
            not settings.DEFAULT_FROM_EMAIL
            or (
                settings.EMAIL_BACKEND
                == "django.core.mail.backends.smtp.EmailBackend"
                and not settings.EMAIL_HOST
            )
        ):
            raise EmailDeliveryUnavailable(
                "APK login email delivery is not configured."
            )

        otp = f"{secrets.randbelow(10000):04d}"
        user.apk_login_otp = otp
        user.apk_login_otp_expires_at = timezone.now() + timedelta(minutes=5)
        user.apk_login_uid = data.get("uid")
        user.apk_login_force = data["force"]
        user.save(update_fields=[
            "apk_login_otp",
            "apk_login_otp_expires_at",
            "apk_login_uid",
            "apk_login_force",
        ])

        try:
            sent = send_mail(
                subject="AquaCommunica APK login verification code",
                message=(
                    f"Your AquaCommunica APK login verification code is {otp}. "
                    "It is valid for 5 minutes."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )
        except (OSError, smtplib.SMTPException) as exc:
            _clear_apk_login_otp(user)
            log_auth.exception(
                "APK login OTP email delivery failed | user_id=%s",
                user.id,
            )
            raise EmailDeliveryUnavailable() from exc

        if sent != 1:
            _clear_apk_login_otp(user)
            log_auth.error(
                "APK login OTP email was not sent | user_id=%s",
                user.id,
            )
            raise EmailDeliveryUnavailable()

        log_auth.info(
            "APK login OTP sent | user_id=%s | email=%s | device_uid=%s",
            user.id, user.email, data.get("uid"),
        )

        return success_response(
            "Login verification code sent to your email.",
            {
                "otp_required": True,
            },
        )


class ApkLoginOtpVerifyView(APIView):
    """Verify an APK login OTP and issue the authenticated session tokens."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ApkLoginOtpVerifySerializer(data=request.data)
        validation_error = None
        with transaction.atomic():
            try:
                serializer.is_valid(raise_exception=True)
            except AuthenticationFailed as exc:
                validation_error = exc

        if validation_error is not None:
            raise validation_error

        data = serializer.validated_data
        user = data["user"]
        device_uid = data.get("uid")

        log_auth.info(
            "APK login successful | user_id=%s | email=%s | role=%s | device_uid=%s",
            user.id, user.email, user.role, device_uid,
        )

        record_audit(
            request,
            AuditLog.Action.LOGIN,
            user=user,
            instance=user,
            description=f"User {user.email} logged in (apk)",
            new_values={"device_uid": device_uid} if device_uid else None,
        )

        return success_response(
            "Login successful",
            {
                "user": {
                    "id": user.id,
                    "email": user.email,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "role": user.role,
                    "is_verified": user.is_verified,
                },
                "tokens": {
                    "refresh": data["refresh"],
                    "access": data["access"],
                },
            },
        )


class ApkLogoutView(APIView):
    """Log out the authenticated APK user by invalidating their refresh token."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        log_auth.info(
            "APK logout successful | user_id=%s | email=%s | role=%s",
            request.user.id,
            request.user.email,
            request.user.role,
        )

        record_audit(
            request,
            AuditLog.Action.LOGOUT,
            user=request.user,
            instance=request.user,
            description=f"User {request.user.email} logged out (apk)",
        )

        return success_response("Logout successful.")


def _clear_apk_login_otp(user):
    user.apk_login_otp = None
    user.apk_login_otp_expires_at = None
    user.apk_login_uid = None
    user.apk_login_force = False
    user.save(update_fields=[
        "apk_login_otp",
        "apk_login_otp_expires_at",
        "apk_login_uid",
        "apk_login_force",
    ])
