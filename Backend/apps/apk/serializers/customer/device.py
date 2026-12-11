from rest_framework import serializers

from apps.core.models.device import Devices
from apps.core.models.profiles import UserProfile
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
    transmitter_id = serializers.IntegerField(read_only=True, allow_null=True)
    transmitter_serial_number = serializers.CharField(
        source="transmitter.serial_number",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Tank
        fields = (
            "id",
            "name",
            "transmitter_id",
            "transmitter_serial_number",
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


class ApkDashboardUserInfoSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    dealer = serializers.IntegerField(
        source="dealer_id",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = UserProfile
        fields = (
            "first_name",
            "last_name",
            "email",
            "phone_number",
            "state",
            "district",
            "gst_number",
            "client_type",
            "dealer",
            "validity_from_date",
            "validity_to_date",
        )
        read_only_fields = fields


class ApkDashboardResponseSerializer(serializers.Serializer):
    user_info = serializers.DictField(allow_null=True)
    no_of_devices_mapped = serializers.IntegerField()
    mapped_devices = ApkDashboardDeviceSerializer(many=True)
    tanks = ApkDashboardTankSerializer(many=True)