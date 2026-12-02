import uuid

from django.db import models
from django.core.exceptions import ValidationError

from ..services.device_uuid_encryption import (
    decrypt_device_uuid,
    encrypt_device_uuid,
)
from .profiles import UserProfile, DealerProfile
from .customuser import CustomUser


class DeviceType(models.TextChoices):

    REPEATER_L1 = 'repeater_l1', 'Repeater Level 1'
    REPEATER_L2 = 'repeater_l2', 'Repeater Level 2'
    TRANSMITTER = 'transmitter', 'Transmitter'
    RECEIVER    = 'receiver', 'Receiver'
    GATEWAY     = 'gateway', 'Gateway'
    PUMP_CONTROLLER = 'pump_controller', 'Pump Controller'


class AllocationStatus(models.TextChoices):

    STOCK    = 'stock', 'Stock'
    DEALER   = 'assigned_to_dealer', 'Assigned to Dealer'
    CUSTOMER = 'assigned_to_customer', 'Assigned to Customer'



class Devices(models.Model):

    serial_number = models.CharField(
        max_length=100,
        unique=True,
        db_index=True
    )

    uuid = models.CharField(
        max_length=255,
        unique=True,
        editable=False,
    )

    secert_code = models.CharField(
        max_length=10,
        blank=True,
        default="",
    )

    device_type = models.CharField(
        max_length=20,
        choices=DeviceType.choices,
        default=DeviceType.TRANSMITTER,
        db_index=True
    )

    user_profile = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='devices'
    )

    dealer_profile = models.ForeignKey(
        DealerProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='devices'
    )

    allocation_status = models.CharField(
        max_length=20,
        choices=AllocationStatus.choices,
        default=AllocationStatus.STOCK,
        db_index=True
    )

    is_active = models.BooleanField(
        default=False
    )

    deactivated_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="devices_deactivated"
    )

    deactivated_at = models.DateTimeField(
        null=True,
        blank=True
    )

    created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='devices_created'
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )


    class Meta:
        db_table = 'devices'
        verbose_name = 'Device'
        verbose_name_plural = 'Devices'
        ordering = ['-created_at']

        indexes = [
            models.Index(
                fields=['device_type', 'allocation_status'],
                name='device_type_alloc_idx'
            ),
            models.Index(
                fields=['user_profile', 'is_active'],
                name='device_user_active_idx'
            ),
            models.Index(
                fields=['dealer_profile', 'is_active'],
                name='device_dealer_active_idx'
            ),
            models.Index(
                fields=['allocation_status', 'is_active'],
                name='device_alloc_active_idx'
            ),
        ]


    def clean(self):
        super().clean()

        allocation_status = self.allocation_status

        if allocation_status not in [
            AllocationStatus.CUSTOMER,
            AllocationStatus.DEALER
        ]:
            return

        if allocation_status == AllocationStatus.DEALER:
            profile = self.dealer_profile

        if allocation_status == AllocationStatus.CUSTOMER:
            profile = self.user_profile

        if not profile:
            raise ValidationError(
                "Please select a valid profile for device allocation."
            )

        total_device_count = profile.total_device_count

        total_device_assigned = profile.devices.exclude(pk=self.pk).count()

        if total_device_assigned >= total_device_count:
            raise ValidationError(
                "Total device licence limit reached. Cannot assign another device."
            )

    def save(self, *args, **kwargs):
        if not self.secert_code:
            raise ValidationError(
                {"secert_code": "A non-empty secret code is required."}
            )

        original_uuid = self.uuid
        existing = None
        if self.pk and not self._state.adding:
            existing = type(self).objects.filter(pk=self.pk).values(
                "uuid",
                "secert_code",
            ).first()

        if existing and existing["secert_code"] != self.secert_code:
            current_uuid = existing["uuid"]
            if current_uuid.startswith("v1$"):
                current_uuid = decrypt_device_uuid(
                    current_uuid,
                    existing["secert_code"],
                )
            self.uuid = encrypt_device_uuid(current_uuid, self.secert_code)
        elif not self.uuid:
            self.uuid = encrypt_device_uuid(uuid.uuid4(), self.secert_code)
        elif not str(self.uuid).startswith("v1$"):
            self.uuid = encrypt_device_uuid(self.uuid, self.secert_code)

        if self.uuid != original_uuid and kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"uuid"}

        super().save(*args, **kwargs)
            

    def __str__(self):
        return f"{self.serial_number} - {self.device_type}"


