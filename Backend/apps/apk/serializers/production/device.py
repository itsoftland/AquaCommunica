import logging
import uuid

from rest_framework import serializers

from django.db import transaction

from apps.core.models.device import Devices



class RegisterDeviceSerializer(serializers.ModelSerializer):
    uuid = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=36,
    )
    secert_code = serializers.CharField(
        max_length=10,
        allow_blank=False,
        write_only=True,
    )

    class Meta:

        model = Devices
        fields = [
            'id',
            'uuid',
            'serial_number',
            'secert_code',
            'device_type',
        ]
        read_only_fields = ['id']

    def validate_uuid(self, value):
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise serializers.ValidationError(
                "Provide a valid device UUID."
            ) from exc

    def validate_serial_number(self, value):
        value = value.strip()

        if Devices.objects.filter(serial_number=value).exists():
            raise serializers.ValidationError(
                "Device with this serial number already exists"
            )

        return value

    @transaction.atomic
    def create(self, validated_data):
        user = self.context['request'].user

        return Devices.objects.create(
            **validated_data,
            created_by=user
        )
