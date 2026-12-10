import hmac
import logging

from django.utils import timezone
from django.db import transaction

from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.core.models.customuser import CustomUser
from apps.core.models.profiles import UserProfile
from apps.core.serializers.auth import LoginSerializer


log_auth = logging.getLogger('aquacommunica.authlog')


class ApkLoginSerializer(LoginSerializer):
    """Validate APK credentials and determine whether OTP is required."""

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
            "otp_required": user.role in (
                CustomUser.Role.PARENT_USER,
                CustomUser.Role.CHILD_USER,
            ),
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

        if user.role not in (
            CustomUser.Role.PARENT_USER,
            CustomUser.Role.CHILD_USER,
        ):
            self._clear_otp(user)
            raise AuthenticationFailed("Invalid or expired login OTP.")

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


class ApkParentUserRegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    email = serializers.EmailField(max_length=255)
    state = serializers.CharField(max_length=100)
    district = serializers.CharField(max_length=100)
    phone_number = serializers.CharField(max_length=20)
    address = serializers.CharField()
    pincode = serializers.CharField(max_length=10)
    gst_number = serializers.CharField(max_length=20)
    password = serializers.CharField(
        write_only=True,
        min_length=6,
        style={"input_type": "password"},
    )
    confirm_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )
    client_type = serializers.ChoiceField(
        choices=UserProfile.ClientType.choices,
        required=False,
        allow_null=True,
    )

    def validate_email(self, value):
        email = value.strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "A user with this email already exists."
            )
        return email

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })
        if attrs.get("client_type") is None:
            attrs["client_type"] = UserProfile.ClientType.DIRECT
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop("confirm_password")
        password = validated_data.pop("password")
        client_type = validated_data.pop("client_type")

        user = CustomUser.objects.create_user(
            email=validated_data["email"],
            password=password,
            role=CustomUser.Role.PARENT_USER,
            first_name=validated_data["first_name"],
            last_name=validated_data["last_name"],
            state=validated_data["state"],
            district=validated_data["district"],
        )

        profile = user.user_profile
        for field in (
            "first_name",
            "last_name",
            "phone_number",
            "address",
            "state",
            "district",
            "pincode",
            "gst_number",
        ):
            setattr(profile, field, validated_data[field])
        profile.contact_email = user.email
        profile.client_type = client_type
        profile.save(update_fields=[
            "first_name",
            "last_name",
            "contact_email",
            "phone_number",
            "address",
            "state",
            "district",
            "pincode",
            "gst_number",
            "client_type",
        ])
        return user
