from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.models.audit import AuditLog
from apps.core.models.customuser import CustomUser
from apps.core.models.device import Devices
from apps.core.services.device_uuid_encryption import decrypt_device_uuid
from .views.apk.device import RegisterDeviceView


class RegisterDeviceViewTests(TestCase):

    def setUp(self):
        self.production_user = CustomUser.objects.create_user(
            email="production@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
        )

    def test_registration_returns_generated_uuid_and_secret_code(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            {
                "serial_number": "device-001",
                "device_type": "transmitter",
                "secert_code": "1234567890",
            },
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        device = Devices.objects.get(serial_number="device-001")
        self.assertEqual(response.data["data"]["uuid"], str(device.uuid))
        self.assertTrue(device.uuid.startswith("v1$"))
        self.assertRegex(
            decrypt_device_uuid(device.uuid, "1234567890"),
            r"^[0-9a-f-]{36}$",
        )
        self.assertNotIn("secert_code", response.data["data"])
        audit_log = AuditLog.objects.get(
            action=AuditLog.Action.CREATE,
            object_id=str(device.pk),
        )
        self.assertNotIn("secert_code", audit_log.new_values)

    def test_registration_requires_secret_code(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            {
                "serial_number": "device-without-secret",
                "device_type": "transmitter",
            },
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            Devices.objects.filter(serial_number="device-without-secret").exists()
        )
