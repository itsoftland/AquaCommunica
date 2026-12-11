import logging

from django.contrib.auth import authenticate, get_user_model
from django.utils import timezone

from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, APIException
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer

from apps.core.authentication import session_error_message
from ..models.customuser import CustomUser


log_auth = logging.getLogger('aquacommunica.authlog')


class SessionAlreadyActive(APIException):
    """Raised when the account is already logged in on another device."""

    status_code = 409
    default_code = "session_active"
    default_detail = {
        "detail": "This account is already logged in on another device.",
        "code": "session_active",
    }


class LoginSerializer(serializers.Serializer):

    email = serializers.EmailField()
    password = serializers.CharField(
        write_only=True,
        style={"input_type": 'password'}
    )
    # Set to true once the user confirms logging out the other device.
    force = serializers.BooleanField(required=False, default=False)

    def authenticate_user(self, attrs):
        email = attrs.get("email")
        password = attrs.get("password")

        user = authenticate(
            request=self.context.get("request"),
            email=email,
            password=password,
        )

        if not user:

            log_auth.info("login failed due to Invalid email or password. | email=%s", email)
            raise AuthenticationFailed(
                "Invalid email or password."
            )

        return user

    def validate_user(self, user, attrs):
        email = user.email

        if not user.is_active:

            log_auth.info("login failed due to account is inactive. | email=%s", email)
            raise PermissionDenied(
                "Your account is inactive."
            )

        if not user.is_verified:

            log_auth.info("login failed due to account is not verified | email=%s", email)
            raise PermissionDenied(
                "Your account is not verified."
            )

        if user.role in (
            CustomUser.Role.PARENT_USER,
            CustomUser.Role.DEALER
        ):
            attr = (
                "user_profile"
                if user.role == CustomUser.Role.PARENT_USER
                else "dealer_profile"
            )
            profile = getattr(user, attr, None)

            if profile is None:

                log_auth.info("login failed due to missing profile | email=%s", email)
                raise PermissionDenied(
                    "We can't find your profile. Contact admin."
                )

            if not profile.is_profile_active:

                log_auth.info("login failed due to inactive profile | email=%s", email)
                raise PermissionDenied(
                    "Your profile is not active. Contact admin."
                )


            if (
                profile.validity_to_date is None
                or profile.validity_to_date < timezone.localdate()
            ):

                log_auth.info("login failed due to missing/expired profile validity | email=%s", email)
                raise PermissionDenied(
                    "Your profile validity is missing or has expired. Contact admin for renewal."
                )

        # Already logged in elsewhere: ask the caller to confirm first.
        if user.session_id and not attrs.get("force"):
            log_auth.info("login blocked, session already active | email=%s", email)
            raise SessionAlreadyActive()

    def create_login_session(self, user):
        # A new session invalidates tokens issued to any other device.
        session_id = user.start_new_session()

        refresh = RefreshToken.for_user(user)
        refresh["session_id"] = session_id

        return {
            "user": user,
            "refresh": str(refresh),
            "access": str(refresh.access_token),
        }

    def validate(self, attrs):
        user = self.authenticate_user(attrs)
        self.validate_user(user, attrs)
        return self.create_login_session(user)



User = get_user_model()


class UserRegisterSerializer(serializers.ModelSerializer):

    password = serializers.CharField(
        write_only=True,
        min_length=6,
        style={"input_type": "password"},
    )

    password_confirm = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    class Meta:

        model = User
        fields = [
            "email",
            "password",
            "password_confirm",
            "role",
            "state",
            "district",
            "dealer",
            "parent_profile",
        ]

    def validate_email(self, email):

        email = email.lower().strip()

        if User.objects.filter(email=email).exists():

            log_auth.info("Registration fail - email already exist | email=%s", email)
            raise serializers.ValidationError(
               { "A user with this email already exists."}
            )


        return email


    def validate_role(self, role):

        request = self.context.get("request")

        user = request.user
        created_by_role = user.role

        if (
            role == CustomUser.Role.DEALER_EXECUTIVE
            and created_by_role != CustomUser.Role.DEALER
        ):
            log_auth.info(
                "Registration fail - only dealers can create dealer executives"
            )
            raise PermissionDenied(
                "Only dealer users can create dealer executive users."
            )

        if user.is_superadmin:

            allowed_roles = [
                "executive",
                "dealer",
                "production",
                "parent_user",
                "technician",
            ]

            if role not in allowed_roles:

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you can't create {role} user"
                )
            
        elif created_by_role == CustomUser.Role.EXECUTIVE:

            if role != "parent_user":

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you don't have permission to create {role} user"
                )

        elif created_by_role == CustomUser.Role.DEALER:

            if role not in (
                CustomUser.Role.PARENT_USER,
                CustomUser.Role.DEALER_EXECUTIVE,
            ):

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you don't have permission to create {role} user"
                )

        elif created_by_role == CustomUser.Role.DEALER_EXECUTIVE:
            raise PermissionDenied(
                "Dealer executives have view-only access to user accounts."
            )
            
        elif user.is_parent_user:

            allowed_roles = [
                "child_user",
            ]

            if role not in allowed_roles:

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you can't create {role} user"
                )
            
        elif created_by_role in ["child_user", "production", "technician"]:

            log_auth.info("Registration fail - don't have permission to create user")

            raise PermissionDenied(
                {
                    "you dont have permission to create user"
                }
            )

        return role
    

    def validate(self, attrs):

        password = attrs.get("password")
        password_confirm = attrs.get("password_confirm")

        if password != password_confirm:

            log_auth.info("Registration failed due to password do not match")
            raise serializers.ValidationError(
                {
                    "password_confirm": "Passwords do not match."
                }
            )

        if attrs.get("role") == CustomUser.Role.DEALER_EXECUTIVE:
            location_errors = {}
            for field in ("state", "district"):
                value = attrs.get(field)
                if not value or not value.strip():
                    location_errors[field] = "This field is required."
                else:
                    attrs[field] = value.strip()

            if location_errors:
                raise serializers.ValidationError(location_errors)

        return attrs


    def create(self, validated_data):
        validated_data.pop("password_confirm")
        password = validated_data.pop("password")
        request = self.context.get("request")

        if request is None or not request.user.is_authenticated:
            raise serializers.ValidationError(
                "An authenticated user is required to create an account."
            )

        created_by = request.user
        role = validated_data.get("role")
        requested_dealer = validated_data.pop("dealer", None)
        requested_parent_profile = validated_data.pop("parent_profile", None)
        dealer = None
        parent_profile = None

        if requested_dealer is not None and role not in (
            CustomUser.Role.PARENT_USER,
            CustomUser.Role.DEALER_EXECUTIVE,
        ):
            raise serializers.ValidationError({
                "dealer": "A dealer can only be assigned to a parent or dealer executive."
            })

        if role == CustomUser.Role.DEALER_EXECUTIVE:
            if created_by.role != CustomUser.Role.DEALER:
                raise serializers.ValidationError({
                    "role": "Only a dealer can create a dealer executive."
                })
            if requested_dealer not in (None, created_by):
                raise serializers.ValidationError({
                    "dealer": "A dealer executive must belong to the creating dealer."
                })
            dealer = created_by
        elif role == CustomUser.Role.PARENT_USER:
            if created_by.role == CustomUser.Role.DEALER:
                if requested_dealer not in (None, created_by):
                    raise serializers.ValidationError({
                        "dealer": "A dealer can only assign users to its own account."
                    })
                dealer = created_by
            elif created_by.role in (
                CustomUser.Role.SUPERADMIN,
                CustomUser.Role.EXECUTIVE,
            ):
                dealer = requested_dealer
                if created_by.role == CustomUser.Role.EXECUTIVE:
                    validated_data["state"] = created_by.state or ""
                    validated_data["district"] = created_by.district or ""
            elif requested_dealer is not None:
                raise serializers.ValidationError({
                    "dealer": "You cannot assign this user to a dealer."
                })

        if role == CustomUser.Role.CHILD_USER:
            if created_by.role != CustomUser.Role.PARENT_USER:
                raise serializers.ValidationError({
                    "parent_profile": "Only a parent user can create a child user."
                })
            if (
                requested_parent_profile is not None
                and requested_parent_profile != created_by
            ):
                raise serializers.ValidationError({
                    "parent_profile": "A child user must belong to the creating parent user."
                })

            parent_profile = created_by
            profile = getattr(created_by, "user_profile", None)
            if profile is None:
                raise serializers.ValidationError({
                    "role": "The parent user does not have a license profile."
                })

            child_count = CustomUser.objects.filter(
                parent_profile=parent_profile,
                role=CustomUser.Role.CHILD_USER,
            ).count()
            available_child_users = profile.child_user_count - child_count
            if available_child_users < 1:
                raise serializers.ValidationError({
                    "role": (
                        f"No child user slots available. "
                        f"Available count: {max(available_child_users, 0)}."
                    )
                })
        elif requested_parent_profile is not None:
            raise serializers.ValidationError({
                "parent_profile": "Only child users can be assigned a parent profile."
            })

        user = User.objects.create_user(
            password=password,
            created_by=created_by,
            dealer=dealer,
            parent_profile=parent_profile,
            **validated_data
        )

        return user


class SessionTokenRefreshSerializer(TokenRefreshSerializer):

    def validate(self, attrs):
        try:
            refresh = RefreshToken(attrs["refresh"])
        except TokenError as e:
            raise InvalidToken(e.args[0])

        user = User.objects.filter(pk=refresh.get("user_id")).first()
        message = session_error_message(user, refresh)
        if message:
            raise InvalidToken(message)

        return super().validate(attrs)


class LogoutSerializer(serializers.Serializer):

    refresh = serializers.CharField()

    def validate(self, attrs):

        self.token = attrs["refresh"]

        return attrs

    def save(self, **kwargs):

        try:
            refresh_token = RefreshToken(self.token)
            refresh_token.blacklist()
            user_id = refresh_token.get("user_id")
            user = User.objects.filter(pk=user_id).first()
            if user and user.session_id == refresh_token.get("session_id"):
                user.end_session()
        except TokenError:
            raise serializers.ValidationError(
                {"refresh": "Invalid or expired refresh token."}
            )
