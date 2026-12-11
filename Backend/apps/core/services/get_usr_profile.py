import logging

from rest_framework.exceptions import PermissionDenied

from ..models.profiles import UserProfile, CustomUser


action_log = logging.getLogger('aquacommunica.action.log')


def get_user_profile(pk):
    """Retrieve a user profile by its primary key.

    Raises ``UserProfile.DoesNotExist`` if no matching profile exists.
    """
    user_profile = UserProfile.objects.get(pk=pk)
    return user_profile
   

def get_user(pk):

    user = CustomUser.objects.get(pk=pk)
    return user


def get_user_profiles_list(user):

    if user.is_superadmin:
        return UserProfile.objects.filter(
            client_type=UserProfile.ClientType.DIRECT
        )

    if user.role == CustomUser.Role.DEALER_EXECUTIVE:
        if not user.dealer_id:
            return UserProfile.objects.none()

        return UserProfile.objects.filter(
            dealer_id=user.dealer_id,
            district=user.district or "",
            client_type=UserProfile.ClientType.DEALER,
        )

    if user.role in (
        CustomUser.Role.DEALER,
        CustomUser.Role.EXECUTIVE,
    ):

        user_created_profiles = UserProfile.objects.filter(
            created_by=user
        )

        return user_created_profiles

    action_log.warning(
        f"User profile list denied: requested_by={user.id}, role={user.role}"
    )

    raise PermissionDenied("You do not have permission to view user profiles.")


def can_view_user_profile(user, profile):
    if user.is_superadmin:
        return True

    if user.role == CustomUser.Role.DEALER_EXECUTIVE:
        return bool(
            user.dealer_id
            and profile.dealer_id == user.dealer_id
            and profile.district == (user.district or "")
            and profile.client_type == UserProfile.ClientType.DEALER
        )

    return profile.created_by_id == user.id
