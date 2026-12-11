from apps.core.models.profiles import UserProfile
from apps.core.models.device import Devices


class ParentUserProfileNotFoundError(Exception):
    pass


def get_apk_dashboard_data(parent_user):
    profile = (
        UserProfile.objects
        .select_related("user", "dealer")
        .filter(user=parent_user)
        .first()
    )
    if profile is None:
        raise ParentUserProfileNotFoundError

    return {
        "profile": profile,
        "devices": list(profile.devices.all()),
        "tanks": list(profile.tanks.select_related("transmitter")),
    }


def get_apk_executive_dashboard_devices(executive):
    return list(
        Devices.objects.filter(
            user_profile__district=executive.district or "",
        )
    )


def get_apk_dealer_executive_dashboard_devices(dealer_executive):
    if dealer_executive.dealer_id is None:
        return []

    return list(
        Devices.objects.filter(
            user_profile__dealer_id=dealer_executive.dealer_id,
            user_profile__district=dealer_executive.district or "",
        )
    )
