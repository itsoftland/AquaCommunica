from django.db.models import Q

from apps.core.models.device import AllocationStatus, Devices
from apps.core.models.profiles import UserProfile
from apps.core.models.tank import Tank, TankRoute
from apps.core.models.customuser import CustomUser


class DeviceSerialNotFoundError(Exception):
    pass


class DeviceAlreadyMappedError(Exception):
    pass


def get_available_device_by_serial_number(serial_number):
    device = Devices.objects.filter(serial_number=serial_number).first()
    if device is None:
        raise DeviceSerialNotFoundError

    is_mapped = (
        device.user_profile_id is not None
        or device.dealer_profile_id is not None
        or device.allocation_status != AllocationStatus.STOCK
    )
    if is_mapped:
        raise DeviceAlreadyMappedError

    return device


class DeviceConfigAccessDeniedError(Exception):
    pass


class MappedDeviceNotFoundError(Exception):
    pass


def get_device_config(user, serial_number):
    if user.role == CustomUser.Role.PARENT_USER:
        profiles = UserProfile.objects.filter(user=user)
    elif user.role == CustomUser.Role.EXECUTIVE:
        profiles = UserProfile.objects.filter(district=user.district or "")
    elif user.role == CustomUser.Role.TECHNICIAN:
        profiles = UserProfile.objects.all()
    elif user.role == CustomUser.Role.DEALER:
        profiles = UserProfile.objects.filter(dealer=user)
    elif user.role == CustomUser.Role.DEALER_EXECUTIVE:
        if not user.dealer_id:
            raise MappedDeviceNotFoundError
        profiles = UserProfile.objects.filter(
            dealer_id=user.dealer_id,
            district=user.district or "",
        )
    else:
        raise DeviceConfigAccessDeniedError

    device = Devices.objects.filter(
        user_profile__in=profiles,
        serial_number=serial_number,
    ).first()
    if device is None:
        raise MappedDeviceNotFoundError

    tanks = list(
        Tank.objects.filter(user_profile__in=profiles)
        .filter(Q(tank_devices__device=device) | Q(transmitter=device))
        .distinct()
        .order_by("id")
    )
    incoming_devices = list(
        Devices.objects.filter(
            user_profile__in=profiles,
            routes_out__tank__user_profile__in=profiles,
            routes_out__destination=device,
        )
        .distinct()
        .order_by("serial_number")
    )
    outgoing_devices = list(
        Devices.objects.filter(
            user_profile__in=profiles,
            routes_in__tank__user_profile__in=profiles,
            routes_in__source=device,
        )
        .distinct()
        .order_by("serial_number")
    )

    return {
        "serial_number": device.serial_number,
        "device_type": device.device_type,
        "tank_count": len(tanks),
        "tanks": tanks,
        "incoming_device_count": len(incoming_devices),
        "incoming_devices": incoming_devices,
        "outgoing_device_count": len(outgoing_devices),
        "outgoing_devices": outgoing_devices,
    }
