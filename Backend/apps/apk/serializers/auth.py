import hmac
import logging

from django.utils import timezone

from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.core.models.customuser import CustomUser
from apps.core.serializers.auth import LoginSerializer


log_auth = logging.getLogger('aquacommunica.authlog')


class ApkLoginSerializer(LoginSerializer):
    """Validate APK credentials before sending a login OTP."""

    uid = serializers.CharField(required=False, allow_blank=False, max_length=255)

    def validate(self, attrs):
        user = self.authenticate_user(attrs)

        if user.role == CustomUser.Role.SUPERADMIN:
            log_auth.info(
                "apk login denied, role=%s | email=%s",
                user.role, user.email,
            )
            raise PermissionDenied(
                "Super administrators cannot log in to this app."
            )

        self.validate_user(user, attrs)
        return {
            "user": user,
            "uid": attrs.get("uid"),
            "force": attrs.get("force", False),
        }


class ApkLoginOtpVerifySerializer(LoginSerializer):
    """Validate a pending APK login OTP and issue a session."""

    password = serializers.CharField(required=False, write_only=True)
    otp = serializers.RegexField(r"^\d{4}$")

    def validate(self, attrs):
        user = (
            CustomUser.objects.select_for_update()
            .filter(email__iexact=attrs["email"])
            .first()
        )
        if user is None or not user.apk_login_otp:
            raise AuthenticationFailed("Invalid or expired login OTP.")

        if (
            user.apk_login_otp_expires_at is None
            or user.apk_login_otp_expires_at <= timezone.now()
        ):
            self._clear_otp(user)
            raise AuthenticationFailed("Invalid or expired login OTP.")

        if not hmac.compare_digest(user.apk_login_otp, attrs["otp"]):
            raise AuthenticationFailed("Invalid or expired login OTP.")

        if user.role == CustomUser.Role.SUPERADMIN:
            self._clear_otp(user)
            raise PermissionDenied(
                "Super administrators cannot log in to this app."
            )

        force = user.apk_login_force
        self.validate_user(user, {"force": force})
        uid = user.apk_login_uid
        self._clear_otp(user)

        data = self.create_login_session(user)
        data["uid"] = uid
        return data

    @staticmethod
    def _clear_otp(user):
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
