from apps.core.models.device import AllocationStatus, Devices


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
