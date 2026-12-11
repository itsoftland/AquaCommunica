from rest_framework import serializers

from apps.core.models.device import Devices
from apps.core.models.tank import Tank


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


class DeviceConfigConnectedDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Devices
        fields = ("serial_number", "device_type")
        read_only_fields = fields


class DeviceConfigTankSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tank
        fields = ("id", "name")
        read_only_fields = fields


class DeviceConfigResponseSerializer(serializers.Serializer):
    serial_number = serializers.CharField()
    device_type = serializers.CharField()
    tank_count = serializers.IntegerField()
    tanks = DeviceConfigTankSerializer(many=True)
    incoming_device_count = serializers.IntegerField()
    incoming_devices = DeviceConfigConnectedDeviceSerializer(many=True)
    outgoing_device_count = serializers.IntegerField()
    outgoing_devices = DeviceConfigConnectedDeviceSerializer(many=True)


class ApkDashboardDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Devices
        fields = ("id", "serial_number", "device_type")
        read_only_fields = fields


class ApkDashboardTankSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tank
        fields = (
            "id",
            "name",
            "capacity_litres",
            "low_level_thresholds",
            "high_level_thresholds",
            "current_level_precent",
            "status",
            "last_reading_at",
            "location",
            "is_active",
            "created_at",
        )
        read_only_fields = fields


class ApkDashboardResponseSerializer(serializers.Serializer):
    no_of_devices_mapped = serializers.IntegerField()
    mapped_devices = ApkDashboardDeviceSerializer(many=True)
    tanks = ApkDashboardTankSerializer(many=True)