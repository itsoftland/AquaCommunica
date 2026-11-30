import logging

from django.contrib.auth import authenticate, get_user_model
from django.db.models import Count, When, Case, IntegerField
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

    def validate(self, attrs):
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
            CustomUser.Role.USER_ADMIN,
            CustomUser.Role.DEALER
        ):
            attr = (
                "user_profile"
                if user.role == CustomUser.Role.USER_ADMIN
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

        # A new session invalidates tokens issued to any other device.
        session_id = user.start_new_session()

        refresh = RefreshToken.for_user(user)
        refresh["session_id"] = session_id

        return {
            "user": user,
            "refresh": str(refresh),
            "access": str(refresh.access_token),
        }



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
            "dealer",
            "user_admin",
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


        if user.is_superadmin:

            allowed_roles = [
                "executive",
                "dealer",
                "production",
                "user_admin",
            ]

            if role not in allowed_roles:

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you can't create {role} user"
                )
            
        elif created_by_role in ["executive", "dealer" ]:

            if role != "user_admin":

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you don't have permission to create {role} user"
                )
            
        elif user.is_user_admin:

            allowed_roles = [
                "parent_user", 
                "child_user",
            ]

            if role not in allowed_roles:

                log_auth.info("Registration fail - don't have permission to create %s", role)

                raise PermissionDenied(
                    f"you can't create {role} user"
                )
            
        elif created_by_role in   ["parent_user" , "child_user" , "production"]:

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

        return attrs


    def create(self, validated_data):

        # Remove password_confirm because it is
        # only used for validation
        validated_data.pop("password_confirm")

        # Remove password so we can hash it properly
        password = validated_data.pop("password")

        request = self.context.get("request")

        created_by = request.user if request else None

        dealer = None
        user_admin = None

        if created_by.role == "dealer":
            dealer = request.user

        if created_by.role == "user_admin":
            user = request.user
            user_admin = user

            profile = user.user_profile

            stats = CustomUser.objects.filter(
                    user_admin=user_admin,
                    role__in=[
                        CustomUser.Role.PARENT_USER,
                        CustomUser.Role.CHILD_USER,
                    ],
                ).aggregate(
                    total=Count("id"),
                    parent_user=Count(Case(When(role=CustomUser.Role.PARENT_USER,  then=1), output_field=IntegerField())),
                    child_user=Count(Case(When(role=CustomUser.Role.CHILD_USER,  then=1), output_field=IntegerField()))
                )

            # Only one parent user is allowed under a user admin, whatever
            # the license allows.
            active_parents = CustomUser.objects.filter(
                user_admin=user_admin,
                role=CustomUser.Role.PARENT_USER,
                is_active=True,
            ).count()
            available_parent_user = (
                min(profile.parent_user_count, CustomUser.MAX_PARENT_USERS_PER_ADMIN)
                - active_parents
            )

            available_child_user = (
                profile.child_user_count - stats["child_user"]
            )

            role = validated_data.get("role")

            if role == "parent_user":
                if available_parent_user < 1:
                    log_auth.warning(
                        "Registration fail - parent user limit reached | user_admin=%s",
                        user_admin.id,
                    )
                    raise serializers.ValidationError({
                        "role": (
                            "Only one parent user is allowed under a user admin."
                            if active_parents >= CustomUser.MAX_PARENT_USERS_PER_ADMIN
                            else f"No parent user slots available. "
                                 f"Available count: {max(available_parent_user, 0)}."
                        )
                    })

            if role == "child_user":
                if available_child_user < 1:
                    raise serializers.ValidationError({
                        "role": (
                            f"No child user slots available. "
                            f"Available count: {available_child_user}."
                        )
                    })

        # Use CustomUserManager.create_user()
        user = User.objects.create_user(
            password=password,
            created_by=created_by,
            dealer=dealer,
            user_admin=user_admin,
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
