from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied

from django.utils import timezone

from .models.customuser import CustomUser


class CanDeleteUser(BasePermission):
    """
    Controls which user roles can delete other users
    based on role and creator.
    """

    DELETE_RULES = {
        "superadmin": [
            "superadmin",
            "executive",
            "dealer",
            "production",
            "user_admin",
            "parent_user",
            "child_user",
        ],
        "dealer": ["user_admin"],
        "user_admin": ["parent_user", "child_user"],
    }

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
        )

    def has_object_permission(self, request, view, obj):
        current_user = request.user

        # Get roles the current user can manage
        allowed_roles = self.DELETE_RULES.get(
            current_user.role, []
        )

        # Check target user's role
        if obj.role not in allowed_roles:
            raise PermissionDenied(
                "You do not have permission to manage this user."
            )

        # Superadmin can manage all allowed roles
        if current_user.role == "superadmin":
            return True

        # Dealer can manage only user admins created by that dealer
        if current_user.role == "dealer":
            if obj.created_by_id == current_user.id:
                return True

        # User Admin can manage only parents and children
        # created by that User Admin
        elif current_user.role == "user_admin":
            if obj.created_by_id == current_user.id:
                return True

        raise PermissionDenied(
            "You can manage only users created by you."
        )


class CanSetUserPassword(CanDeleteUser):
    """Controls who can set another user's password."""

    def has_object_permission(self, request, view, obj):
        current_user = request.user

        if current_user.role != CustomUser.Role.DEALER:
            return super().has_object_permission(request, view, obj)

        if (
            obj.role in (
                CustomUser.Role.PARENT_USER,
                CustomUser.Role.DEALER_EXECUTIVE,
            )
            and obj.created_by_id == current_user.id
        ):
            return True

        creator = getattr(obj, "created_by", None)
        if (
            obj.role == CustomUser.Role.PARENT_USER
            and creator is not None
            and creator.role == CustomUser.Role.DEALER_EXECUTIVE
            and creator.created_by_id == current_user.id
        ):
            return True

        raise PermissionDenied(
            "You can set passwords only for your parent users and dealer executives."
        )


class CanManageUserProfiles(BasePermission):
    """
    Superadmin can update any user.
    Dealer and executive can update only profiles created by them.
    """
    def has_permission(self, request, view):
        user = request.user

        return (
            user.is_authenticated and
            user.role in ["superadmin", "dealer", "executive"]
        )

    def has_object_permission(self, request, view, obj):
        user = request.user

        if user.role == "superadmin":
            return True

        if user.role in ["dealer", "executive"]:

            return (
                obj.created_by_id == user.id
            )

        raise PermissionDenied(
            "You dont have permission to update this profile"
        )


class IsSuperAdmin(BasePermission):

    def has_permission(self, request, view):

        user = request.user
        return bool(user and user.is_authenticated and user.role == "superadmin")


class LicensePermission(BasePermission):

    def has_permission(self, request, view):

        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superadmin:
            return True

        # Executives and dealers manage customer profiles rather than using a
        # license profile of their own; the views enforce ownership per profile.
        if user.role in (CustomUser.Role.EXECUTIVE, CustomUser.Role.DEALER):
            return True

        if user.role == CustomUser.Role.PARENT_USER:
            owner = user
        elif user.role == CustomUser.Role.CHILD_USER:
            owner = user.parent_profile
        else:
            return True

        profile = getattr(owner, "user_profile", None) if owner else None

        if not profile:
            self.message = "License profile not found. Contact Administrator"
            return False

        if not profile.is_profile_active:
            self.message = "Profile is deactivated. Contact Administrator"
            return False

        if profile.validity_to_date and timezone.now().date() > profile.validity_to_date:
            self.message = f'License Expired (ID: {profile.profile_id}). Contact Administrator.'
            return False

        dealer = owner.dealer if user.role == CustomUser.Role.PARENT_USER else None
        if dealer and not dealer.is_active:
            self.message = 'Dealer account is deactivated. Contact Administrator.'
            return False

        return True
