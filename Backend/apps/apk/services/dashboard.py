from apps.core.models.profiles import UserProfile
from apps.core.models.device import Devices


class ParentUserProfileNotFoundError(Exception):
    pass


def get_apk_dashboard_data(parent_user):
    profile = UserProfile.objects.filter(user=parent_user).first()
    if profile is None:
        raise ParentUserProfileNotFoundError

    return {
        "devices": list(profile.devices.all()),
        "tanks": list(profile.tanks.all()),
    }


def get_apk_executive_dashboard_devices(executive):
    return list(
        Devices.objects.filter(
            user_profile__district=executive.district or "",
        )
    )
