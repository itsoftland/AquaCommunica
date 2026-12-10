from rest_framework import serializers

from apps.core.models.device import Devices


class CheckDeviceSerialSerializer(serializers.Serializer):
    serial_number = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=100,
        trim_whitespace=True,
    )


class DeviceSerialLookupResponseSerializer(serializers.Serializer):
    serial_number = serializers.CharField(read_only=True)
    device_type = serializers.CharField(read_only=True)
    encrypted_uuid = serializers.CharField(source="uuid", read_only=True)