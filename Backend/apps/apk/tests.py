from datetime import date, timedelta

from django.core import mail
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.models.audit import AuditLog
from apps.core.models.customuser import CustomUser
from apps.core.models.device import Devices
from apps.core.models.profiles import UserProfile
from apps.core.models.tank import Tank, TankDevice, TankRoute
from apps.core.services.device_uuid_encryption import decrypt_device_uuid
from .tasks import clear_expired_apk_login_otps
from .views.apk.production.device import RegisterDeviceView
from .views.apk.customer.user import ApkDashboardView, CreateParentUserView
from .views.apk.customer.device import CheckDeviceSerialView, DeviceConfigDetailsView
from .views.apk.customer.tank import ApkCreateTankView, ApkTankDeviceConfigView
from .views.apk.auth import (
    ApkLoginOtpVerifyView,
    ApkLoginView,
    ApkLogoutView,
)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@example.com",
)
class ApkLoginViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()

    def test_non_parent_or_child_login_returns_tokens_without_otp(self):
        user = CustomUser.objects.create_user(
            email="apk-production@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
            is_verified=True,
        )
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/",
            {"email": user.email, "password": "test-password"},
            format="json",
        )

        response = ApkLoginView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["data"]["otp_required"])
        self.assertIn("access", response.data["data"]["tokens"])
        self.assertEqual(mail.outbox, [])
        user.refresh_from_db()
        self.assertIsNone(user.apk_login_otp)
        self.assertIsNotNone(user.session_id)

    def test_child_user_login_sends_otp_and_records_device_uid(self):
        user = CustomUser.objects.create_user(
            email="apk-device@example.com",
            password="test-password",
            role=CustomUser.Role.CHILD_USER,
            is_verified=True,
            first_name="Taylor",
            last_name="Ng",
        )
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/",
            {
                "email": user.email,
                "password": "test-password",
                "uid": "device-uid-001",
            },
            format="json",
        )

        login_response = ApkLoginView.as_view()(request)
        user.refresh_from_db()
        self.assertTrue(login_response.data["data"]["otp_required"])
        self.assertRegex(user.apk_login_otp, r"^\d{4}$")
        self.assertEqual(len(mail.outbox), 1)
        verify_request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/verify-otp/",
            {"email": user.email, "otp": user.apk_login_otp},
            format="json",
        )
        response = ApkLoginOtpVerifyView.as_view()(verify_request)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(login_response.data["data"]["otp_required"])
        self.assertIn("access", response.data["data"]["tokens"])
        self.assertEqual(
            response.data["data"]["user"]["first_name"],
            "Taylor",
        )
        self.assertEqual(
            response.data["data"]["user"]["last_name"],
            "Ng",
        )
        audit_log = AuditLog.objects.get(
            action=AuditLog.Action.LOGIN,
            object_id=str(user.pk),
        )
        self.assertEqual(
            audit_log.new_values,
            {"device_uid": "device-uid-001"},
        )
        user.refresh_from_db()
        self.assertIsNone(user.apk_login_otp)

    def test_parent_user_login_sends_otp(self):
        user = CustomUser.objects.create_user(
            email="apk-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
            is_verified=True,
        )
        profile = user.user_profile
        profile.is_profile_active = True
        profile.validity_to_date = timezone.localdate() + timedelta(days=1)
        profile.save(update_fields=["is_profile_active", "validity_to_date"])
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/",
            {"email": user.email, "password": "test-password"},
            format="json",
        )

        response = ApkLoginView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["data"]["otp_required"])
        self.assertEqual(len(mail.outbox), 1)
        user.refresh_from_db()
        self.assertRegex(user.apk_login_otp, r"^\d{4}$")
        self.assertIsNone(user.session_id)

    def test_expired_otp_is_cleared_and_rejected(self):
        user = CustomUser.objects.create_user(
            email="apk-expired@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
            is_verified=True,
            apk_login_otp="0123",
            apk_login_otp_expires_at=timezone.now() - timedelta(seconds=1),
        )
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/verify-otp/",
            {"email": user.email, "otp": "0123"},
            format="json",
        )

        response = ApkLoginOtpVerifyView.as_view()(request)

        self.assertEqual(response.status_code, 401)
        user.refresh_from_db()
        self.assertIsNone(user.apk_login_otp)

    def test_cleanup_task_clears_expired_otps(self):
        user = CustomUser.objects.create_user(
            email="apk-cleanup@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
            apk_login_otp="0456",
            apk_login_otp_expires_at=timezone.now() - timedelta(seconds=1),
            apk_login_uid="device-uid-002",
            apk_login_force=True,
        )

        self.assertEqual(clear_expired_apk_login_otps(), 1)
        user.refresh_from_db()
        self.assertIsNone(user.apk_login_otp)
        self.assertIsNone(user.apk_login_uid)
        self.assertFalse(user.apk_login_force)

    def test_superadmin_cannot_login(self):
        user = CustomUser.objects.create_user(
            email="apk-superadmin@example.com",
            password="test-password",
            role=CustomUser.Role.SUPERADMIN,
            is_verified=True,
        )
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/login/",
            {"email": user.email, "password": "test-password"},
            format="json",
        )

        response = ApkLoginView.as_view()(request)

        self.assertEqual(response.status_code, 403)


class ApkParentUserRegistrationTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.data = {
            "first_name": "Avery",
            "last_name": "Patel",
            "email": "avery@example.com",
            "state": "Gujarat",
            "district": "Ahmedabad",
            "phone_number": "9876543210",
            "address": "12 Example Road",
            "pincode": "380001",
            "gst_number": "GST123456",
            "password": "secure-password",
            "confirm_password": "secure-password",
        }

    def test_creates_parent_and_updates_profile_with_default_direct_type(self):
        self.data["client_type"] = None
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/create-parent-user/",
            self.data,
            format="json",
        )

        response = CreateParentUserView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        user = CustomUser.objects.get(email="avery@example.com")
        profile = user.user_profile
        self.assertEqual(user.role, CustomUser.Role.PARENT_USER)
        self.assertTrue(user.check_password("secure-password"))
        self.assertEqual(user.first_name, "Avery")
        self.assertEqual(user.state, "Gujarat")
        self.assertEqual(profile.first_name, "Avery")
        self.assertEqual(profile.contact_email, "avery@example.com")
        self.assertEqual(profile.phone_number, "9876543210")
        self.assertEqual(profile.address, "12 Example Road")
        self.assertEqual(profile.state, "Gujarat")
        self.assertEqual(profile.district, "Ahmedabad")
        self.assertEqual(profile.pincode, "380001")
        self.assertEqual(profile.gst_number, "GST123456")
        self.assertEqual(profile.client_type, "direct")

    def test_accepts_dealer_client_type(self):
        self.data["client_type"] = "dealer"
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/create-parent-user/",
            self.data,
            format="json",
        )

        response = CreateParentUserView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            CustomUser.objects.get(email="avery@example.com").user_profile.client_type,
            "dealer",
        )

    def test_rejects_mismatched_password_confirmation(self):
        self.data["confirm_password"] = "different-password"
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/create-parent-user/",
            self.data,
            format="json",
        )

        response = CreateParentUserView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(CustomUser.objects.filter(email="avery@example.com").exists())


class ApkDashboardViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.parent = CustomUser.objects.create_user(
            email="dashboard-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.child = CustomUser.objects.create_user(
            email="dashboard-child@example.com",
            password="test-password",
            role=CustomUser.Role.CHILD_USER,
            parent_profile=self.parent,
        )
        self.other_parent = CustomUser.objects.create_user(
            email="dashboard-other-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.parent_device_one = Devices.objects.create(
            serial_number="dashboard-device-001",
            device_type="receiver",
            user_profile=self.parent.user_profile,
            secert_code="dash001",
        )
        self.parent_device_two = Devices.objects.create(
            serial_number="dashboard-device-002",
            device_type="gateway",
            user_profile=self.parent.user_profile,
            secert_code="dash002",
        )
        Devices.objects.create(
            serial_number="other-parent-device",
            device_type="transmitter",
            user_profile=self.other_parent.user_profile,
            secert_code="dash003",
        )

    def get_dashboard(self, user):
        request = self.factory.get("/AQUACOMMUNICA/apk/dashboard/")
        force_authenticate(request, user=user)
        return ApkDashboardView.as_view()(request)

    def test_parent_receives_count_and_its_allocated_devices(self):
        response = self.get_dashboard(self.parent)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["no_of_devices_mapped"], 2)
        self.assertEqual(response.data["data"]["tanks"], [])
        self.assertCountEqual(
            response.data["data"]["mapped_devices"],
            [
                {
                    "id": self.parent_device_one.id,
                    "serial_number": "dashboard-device-001",
                    "device_type": "receiver",
                },
                {
                    "id": self.parent_device_two.id,
                    "serial_number": "dashboard-device-002",
                    "device_type": "gateway",
                },
            ],
        )

    def test_child_receives_parent_profile_devices(self):
        Tank.objects.create(
            name="Parent tank",
            user_profile=self.parent.user_profile,
            capacity_litres=900,
        )
        response = self.get_dashboard(self.child)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["no_of_devices_mapped"], 2)
        self.assertEqual(response.data["data"]["tanks"][0]["name"], "Parent tank")
        self.assertEqual(
            response.data["data"]["user_info"]["email"],
            self.parent.email,
        )
        self.assertIsNone(response.data["data"]["tanks"][0]["transmitter_id"])
        self.assertIsNone(
            response.data["data"]["tanks"][0]["transmitter_serial_number"]
        )
        self.assertNotIn(
            "other-parent-device",
            [
                device["serial_number"]
                for device in response.data["data"]["mapped_devices"]
            ],
        )

    def test_executive_receives_devices_from_matching_profile_district(self):
        executive = CustomUser.objects.create_user(
            email="dashboard-executive@example.com",
            password="test-password",
            role=CustomUser.Role.EXECUTIVE,
            district="North",
        )
        self.parent.user_profile.district = "North"
        self.parent.user_profile.save(update_fields=["district"])
        self.other_parent.user_profile.district = "South"
        self.other_parent.user_profile.save(update_fields=["district"])

        response = self.get_dashboard(executive)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["no_of_devices_mapped"], 2)
        self.assertCountEqual(
            response.data["data"]["mapped_devices"],
            [
                {
                    "id": self.parent_device_one.id,
                    "serial_number": "dashboard-device-001",
                    "device_type": "receiver",
                },
                {
                    "id": self.parent_device_two.id,
                    "serial_number": "dashboard-device-002",
                    "device_type": "gateway",
                },
            ],
        )
        self.assertEqual(response.data["data"]["tanks"], [])
        self.assertIsNone(response.data["data"]["user_info"])

    def test_dealer_executive_receives_own_info_and_scoped_devices(self):
        dealer = CustomUser.objects.create_user(
            email="dashboard-scoped-dealer@example.com",
            password="test-password",
            role=CustomUser.Role.DEALER,
        )
        dealer_executive = CustomUser.objects.create_user(
            email="dashboard-dealer-executive@example.com",
            password="test-password",
            role=CustomUser.Role.DEALER_EXECUTIVE,
            first_name="District",
            last_name="Executive",
            state="Example State",
            district="North",
            dealer=dealer,
        )
        self.parent.user_profile.dealer = dealer
        self.parent.user_profile.district = "North"
        self.parent.user_profile.save(update_fields=["dealer", "district"])
        self.other_parent.user_profile.dealer = dealer
        self.other_parent.user_profile.district = "South"
        self.other_parent.user_profile.save(update_fields=["dealer", "district"])

        other_dealer = CustomUser.objects.create_user(
            email="dashboard-other-dealer@example.com",
            password="test-password",
            role=CustomUser.Role.DEALER,
        )
        outside_parent = CustomUser.objects.create_user(
            email="dashboard-outside-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        outside_parent.user_profile.dealer = other_dealer
        outside_parent.user_profile.district = "North"
        outside_parent.user_profile.save(update_fields=["dealer", "district"])
        Devices.objects.create(
            serial_number="dashboard-outside-device",
            device_type="transmitter",
            user_profile=outside_parent.user_profile,
            secert_code="dash004",
        )

        response = self.get_dashboard(dealer_executive)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["no_of_devices_mapped"], 2)
        self.assertCountEqual(
            response.data["data"]["mapped_devices"],
            [
                {
                    "id": self.parent_device_one.id,
                    "serial_number": "dashboard-device-001",
                    "device_type": "receiver",
                },
                {
                    "id": self.parent_device_two.id,
                    "serial_number": "dashboard-device-002",
                    "device_type": "gateway",
                },
            ],
        )
        self.assertEqual(
            response.data["data"]["user_info"],
            {
                "first_name": "District",
                "last_name": "Executive",
                "email": dealer_executive.email,
                "phone_number": None,
                "state": "Example State",
                "district": "North",
                "gst_number": None,
                "client_type": None,
                "dealer": dealer.id,
                "validity_from_date": None,
                "validity_to_date": None,
            },
        )

    def test_parent_receives_tank_details(self):
        dealer = CustomUser.objects.create_user(
            email="dashboard-dealer@example.com",
            password="test-password",
            role=CustomUser.Role.DEALER,
        )
        profile = self.parent.user_profile
        profile.first_name = "Dashboard"
        profile.last_name = "Parent"
        profile.phone_number = "5551234567"
        profile.state = "Example State"
        profile.district = "Example District"
        profile.gst_number = "GST123456"
        profile.client_type = UserProfile.ClientType.DEALER
        profile.dealer = dealer
        profile.validity_from_date = date(2026, 1, 1)
        profile.validity_to_date = date(2026, 12, 31)
        profile.save()

        transmitter = Devices.objects.create(
            serial_number="dashboard-tank-transmitter",
            device_type="transmitter",
            user_profile=self.parent.user_profile,
            secert_code="dashtx001",
        )
        Tank.objects.create(
            name="Dashboard tank",
            user_profile=self.parent.user_profile,
            transmitter=transmitter,
            capacity_litres=1500,
            location="North field",
            current_level_precent="42.50",
            is_active=True,
        )

        response = self.get_dashboard(self.parent)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.data["data"].keys())[0],
            "user_info",
        )
        tank_data = response.data["data"]["tanks"][0]
        self.assertEqual(
            response.data["data"]["user_info"],
            {
                "first_name": "Dashboard",
                "last_name": "Parent",
                "email": self.parent.email,
                "phone_number": "5551234567",
                "state": "Example State",
                "district": "Example District",
                "gst_number": "GST123456",
                "client_type": "dealer",
                "dealer": dealer.id,
                "validity_from_date": "2026-01-01",
                "validity_to_date": "2026-12-31",
            },
        )
        self.assertEqual(
            {
                key: value
                for key, value in tank_data.items()
                if key != "created_at"
            },
            {
                "id": Tank.objects.get(name="Dashboard tank").id,
                "name": "Dashboard tank",
                "transmitter_id": transmitter.id,
                "transmitter_serial_number": "dashboard-tank-transmitter",
                "capacity_litres": 1500,
                "low_level_thresholds": 20,
                "high_level_thresholds": 90,
                "current_level_precent": "42.50",
                "status": "offline",
                "last_reading_at": None,
                "location": "North field",
                "is_active": True,
            },
        )
        self.assertTrue(tank_data["created_at"])

    def test_other_roles_receive_demo_dashboard_data(self):
        production = CustomUser.objects.create_user(
            email="dashboard-production@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
        )

        response = self.get_dashboard(production)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["data"],
            {
                "no_of_devices_mapped": 0,
                "mapped_devices": [],
                "tanks": [],
                "user_info": None,
            },
        )


class ApkCreateTankViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.parent = CustomUser.objects.create_user(
            email="apk-create-tank-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.transmitter = Devices.objects.create(
            serial_number="apk-create-tank-transmitter",
            device_type="transmitter",
            user_profile=self.parent.user_profile,
            secert_code="tanktx001",
        )

    def post_tank(self, user, data):
        request = self.factory.post(
            reverse("apk-create-tank"),
            data,
            format="json",
        )
        force_authenticate(request, user=user)
        return ApkCreateTankView.as_view()(request)

    def test_parent_can_create_tank_for_own_profile(self):
        response = self.post_tank(
            self.parent,
            {
                "name": "APK tank",
                "transmitter": self.transmitter.pk,
                "capacity_litres": 750,
                "low_level_thresholds": 20,
                "high_level_thresholds": 90,
                "location": "North field",
            },
        )

        self.assertEqual(response.status_code, 201, response.data)
        tank = Tank.objects.get(pk=response.data["data"]["id"])
        self.assertEqual(tank.name, "APK tank")
        self.assertEqual(tank.user_profile, self.parent.user_profile)
        self.assertEqual(tank.created_by, self.parent)
        self.assertEqual(tank.transmitter, self.transmitter)

    def test_only_parent_users_can_create_tanks(self):
        for role in (
            CustomUser.Role.SUPERADMIN,
            CustomUser.Role.CHILD_USER,
            CustomUser.Role.EXECUTIVE,
            CustomUser.Role.DEALER,
            CustomUser.Role.DEALER_EXECUTIVE,
            CustomUser.Role.PRODUCTION,
            CustomUser.Role.TECHNICIAN,
        ):
            with self.subTest(role=role):
                user = CustomUser.objects.create_user(
                    email=f"apk-create-tank-{role}@example.com",
                    password="test-password",
                    role=role,
                )
                response = self.post_tank(
                    user,
                    {
                        "name": "Denied tank",
                        "transmitter": self.transmitter.pk,
                        "capacity_litres": 750,
                        "low_level_thresholds": 20,
                        "high_level_thresholds": 90,
                    },
                )

                self.assertEqual(response.status_code, 403, response.data)

        self.assertFalse(Tank.objects.exists())


class ApkTankDeviceConfigViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.parent = CustomUser.objects.create_user(
            email="apk-tank-config-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.child = CustomUser.objects.create_user(
            email="apk-tank-config-child@example.com",
            password="test-password",
            role=CustomUser.Role.CHILD_USER,
            parent_profile=self.parent,
        )
        self.tank = Tank.objects.create(
            name="APK config tank",
            user_profile=self.parent.user_profile,
            capacity_litres=1000,
            created_by=self.parent,
        )
        self.transmitter = self.create_device("APK-TX", "transmitter")
        self.gateway = self.create_device("APK-GW", "gateway")
        self.receiver = self.create_device("APK-RX", "receiver")
        self.pump_controller = self.create_device("APK-PC", "pump_controller")

    def create_device(self, serial_number, device_type):
        return Devices.objects.create(
            serial_number=serial_number,
            device_type=device_type,
            user_profile=self.parent.user_profile,
            secert_code="apkconfig",
        )

    def request_config(
        self,
        user,
        method,
        data=None,
        route_name="apk-tank-device-config",
    ):
        path = reverse(route_name, args=[self.tank.pk])
        request = getattr(self.factory, method)(path, data, format="json")
        force_authenticate(request, user=user)
        return ApkTankDeviceConfigView.as_view()(request, pk=self.tank.pk)

    def payload(self):
        return {
            "requirements": {
                "transmitter": 1,
                "gateway": 1,
                "receiver": 1,
                "pump_controller": 1,
            },
            "devices": {
                "transmitter": [self.transmitter.pk],
                "gateway": [self.gateway.pk],
                "receiver": [self.receiver.pk],
                "pump_controller": [self.pump_controller.pk],
            },
            "uplink": [self.transmitter.pk, self.gateway.pk],
            "downlink": [self.receiver.pk, self.pump_controller.pk],
        }

    def test_parent_can_configure_and_read_tank_devices(self):
        post_response = self.request_config(self.parent, "post", self.payload())

        self.assertEqual(post_response.status_code, 200, post_response.data)
        self.assertEqual(post_response.data["message"], "Tank devices configured.")
        self.assertEqual(self.tank.tank_devices.count(), 4)
        self.assertEqual(self.tank.requirements.count(), 4)
        self.assertEqual(self.tank.routes.count(), 2)

        get_response = self.request_config(self.parent, "get")

        self.assertEqual(get_response.status_code, 200, get_response.data)
        config = get_response.data["data"]
        self.assertTrue(config["is_configured"])
        self.assertEqual(config["requirements"]["transmitter"], 1)
        self.assertEqual(config["uplink"], [self.transmitter.pk, self.gateway.pk])
        self.assertEqual(
            config["downlink"],
            [self.receiver.pk, self.pump_controller.pk],
        )

    def test_child_can_read_but_cannot_configure_parent_tank(self):
        get_response = self.request_config(self.child, "get")
        post_response = self.request_config(self.child, "post", self.payload())
        put_response = self.request_config(
            self.child,
            "put",
            self.payload(),
            route_name="apk-update-tank-device-config",
        )

        self.assertEqual(get_response.status_code, 200, get_response.data)
        self.assertEqual(post_response.status_code, 403, post_response.data)
        self.assertEqual(put_response.status_code, 403, put_response.data)

    def test_parent_can_update_tank_device_configuration(self):
        self.request_config(self.parent, "post", self.payload())
        repeater = self.create_device("APK-RP1", "repeater_l1")
        payload = self.payload()
        payload["requirements"]["repeater_l1"] = 1
        payload["devices"]["repeater_l1"] = [repeater.pk]
        payload["uplink"] = [
            self.transmitter.pk,
            repeater.pk,
            self.gateway.pk,
        ]

        response = self.request_config(
            self.parent,
            "put",
            payload,
            route_name="apk-update-tank-device-config",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.tank.tank_devices.count(), 5)
        self.assertEqual(self.tank.requirements.count(), 5)
        self.assertEqual(self.tank.routes.count(), 3)

        get_response = self.request_config(self.parent, "get")
        self.assertEqual(
            get_response.data["data"]["uplink"],
            [self.transmitter.pk, repeater.pk, self.gateway.pk],
        )

    def test_user_cannot_read_or_configure_another_users_tank(self):
        other_parent = CustomUser.objects.create_user(
            email="apk-tank-config-other-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.tank2 = Tank.objects.create(
            name="Other tank",
            user_profile=other_parent.user_profile,
            capacity_litres=1000,
            created_by=other_parent,
        )
        request = self.factory.get(
            reverse("apk-tank-device-config", args=[self.tank2.pk])
        )
        force_authenticate(request, user=self.parent)
        get_response = ApkTankDeviceConfigView.as_view()(request, pk=self.tank2.pk)

        self.assertEqual(get_response.status_code, 404, get_response.data)

    def test_invalid_configuration_returns_validation_errors(self):
        response = self.request_config(
            self.parent,
            "post",
            {**self.payload(), "uplink": [self.transmitter.pk, 999999]},
        )

        self.assertEqual(response.status_code, 400, response.data)


class ApkLogoutViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = CustomUser.objects.create_user(
            email="apk-logout@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
            is_verified=True,
        )
        self.user.start_new_session()

    def test_logout_blacklists_refresh_token_and_ends_session(self):
        refresh = RefreshToken.for_user(self.user)
        refresh["session_id"] = self.user.session_id
        request = self.factory.post(
            "/AQUACOMMUNICA/apk-1/logout/",
            {"refresh": str(refresh)},
            format="json",
        )
        force_authenticate(request, user=self.user)

        response = ApkLogoutView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.session_id)


class RegisterDeviceViewTests(TestCase):

    def setUp(self):
        self.production_user = CustomUser.objects.create_user(
            email="production@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
        )

    def test_registration_requires_uuid(self):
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

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Devices.objects.filter(serial_number="device-001").exists())

    def test_registration_accepts_and_encrypts_client_uuid(self):
        client_uuid = "11111111-2222-4333-8444-555555555555"
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            {
                "uuid": client_uuid,
                "serial_number": "device-with-client-uuid",
                "device_type": "transmitter",
                "secert_code": "1234567890",
            },
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        device = Devices.objects.get(serial_number="device-with-client-uuid")
        self.assertEqual(response.data["data"]["uuid"], client_uuid)
        self.assertTrue(device.uuid.startswith("v1$"))
        self.assertEqual(
            decrypt_device_uuid(device.uuid, "1234567890"),
            client_uuid,
        )
        audit_log = AuditLog.objects.get(
            action=AuditLog.Action.CREATE,
            object_id=str(device.pk),
        )
        self.assertEqual(audit_log.new_values["uuid"], str(device.uuid))

    def test_registration_rejects_invalid_client_uuid(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            {
                "uuid": "not-a-uuid",
                "serial_number": "device-with-invalid-uuid",
                "secert_code": "1234567890",
            },
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            Devices.objects.filter(
                serial_number="device-with-invalid-uuid"
            ).exists()
        )

    def test_registration_requires_secret_code(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            {
                "uuid": "11111111-2222-4333-8444-555555555555",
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

    def test_registration_accepts_multiple_devices_in_one_request(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            [
                {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "serial_number": "bulk-device-001",
                    "device_type": "transmitter",
                    "secert_code": "1234567890",
                },
                {
                    "uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
                    "serial_number": "bulk-device-002",
                    "device_type": "receiver",
                    "secert_code": "0987654321",
                },
            ],
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(response.data["data"]["created"]), 2)
        self.assertEqual(response.data["data"]["errors"], [])
        self.assertEqual(
            set(Devices.objects.values_list("serial_number", flat=True)),
            {"bulk-device-001", "bulk-device-002"},
        )
        self.assertEqual(
            AuditLog.objects.filter(
                action=AuditLog.Action.CREATE,
                user=self.production_user,
            ).count(),
            2,
        )
        for item in response.data["data"]["created"]:
            self.assertNotIn("secert_code", item)
        self.assertEqual(
            [item["uuid"] for item in response.data["data"]["created"]],
            [
                "11111111-2222-4333-8444-555555555555",
                "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            ],
        )

    def test_invalid_device_in_batch_is_skipped(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            [
                {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "serial_number": "valid-device",
                    "device_type": "transmitter",
                    "secert_code": "1234567890",
                },
                {
                    "serial_number": "invalid-device",
                    "device_type": "transmitter",
                    "secert_code": "1234567890",
                },
            ],
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 207)
        self.assertEqual(Devices.objects.count(), 1)
        self.assertEqual(
            response.data["data"]["created"][0]["serial_number"],
            "valid-device",
        )
        self.assertEqual(response.data["data"]["errors"][0]["index"], 1)
        self.assertIn("uuid", response.data["data"]["errors"][0]["errors"])

    def test_batch_rejects_duplicate_serial_numbers(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            [
                {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "serial_number": "duplicate-device",
                    "device_type": "transmitter",
                    "secert_code": "1234567890",
                },
                {
                    "uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
                    "serial_number": "duplicate-device",
                    "device_type": "receiver",
                    "secert_code": "0987654321",
                },
            ],
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 207)
        self.assertEqual(Devices.objects.count(), 1)
        self.assertEqual(len(response.data["data"]["created"]), 1)
        self.assertEqual(response.data["data"]["errors"][0]["index"], 1)

    def test_batch_rejects_duplicate_uuids(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/apk-1/register-device/",
            [
                {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "serial_number": "uuid-device-001",
                    "device_type": "transmitter",
                    "secert_code": "1234567890",
                },
                {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "serial_number": "uuid-device-002",
                    "device_type": "receiver",
                    "secert_code": "0987654321",
                },
            ],
            format="json",
        )
        force_authenticate(request, user=self.production_user)

        response = RegisterDeviceView.as_view()(request)

        self.assertEqual(response.status_code, 207)
        self.assertEqual(Devices.objects.count(), 1)
        self.assertEqual(len(response.data["data"]["created"]), 1)
        self.assertEqual(response.data["data"]["errors"][0]["index"], 1)


class CheckDeviceSerialViewTests(TestCase):

    def setUp(self):
        self.parent_user = CustomUser.objects.create_user(
            email="device-lookup-parent@example.com",
            password="test-password",
            role=CustomUser.Role.PARENT_USER,
        )
        self.factory = APIRequestFactory()

    def post_lookup(self, data, user=None):
        request = self.factory.post(
            "/AQUACOMMUNICA/apk/check-device-serial/",
            data,
            format="json",
        )
        if user is not None:
            force_authenticate(request, user=user)
        return CheckDeviceSerialView.as_view()(request)

    def test_returns_stored_encrypted_uuid_for_unmapped_device(self):
        device = Devices.objects.create(
            serial_number="lookup-device-001",
            uuid="11111111-2222-4333-8444-555555555555",
            device_type="receiver",
            secert_code="lookup001",
        )

        response = self.post_lookup(
            {"serial_number": "lookup-device-001"},
            self.parent_user,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["data"],
            {
                "serial_number": "lookup-device-001",
                "device_type": "receiver",
                "encrypted_uuid": device.uuid,
            },
        )
        self.assertTrue(response.data["data"]["encrypted_uuid"].startswith("v1$"))

    def test_returns_not_found_for_unknown_serial_number(self):
        response = self.post_lookup(
            {"serial_number": "unknown-device"},
            self.parent_user,
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data["message"],
            "Device serial number is invalid.",
        )

    def test_rejects_mapped_device_by_profile_or_allocation_status(self):
        Devices.objects.create(
            serial_number="mapped-to-customer",
            uuid="11111111-2222-4333-8444-555555555555",
            secert_code="lookup001",
            user_profile=self.parent_user.user_profile,
        )
        Devices.objects.create(
            serial_number="mapped-to-dealer",
            uuid="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            secert_code="lookup002",
            allocation_status="assigned_to_dealer",
        )

        for serial_number in ("mapped-to-customer", "mapped-to-dealer"):
            with self.subTest(serial_number=serial_number):
                response = self.post_lookup(
                    {"serial_number": serial_number},
                    self.parent_user,
                )
                self.assertEqual(response.status_code, 409)
                self.assertEqual(
                    response.data["message"],
                    "Device is already mapped to a user or dealer.",
                )

    def test_rejects_child_and_non_parent_roles(self):
        child_user = CustomUser.objects.create_user(
            email="device-lookup-child@example.com",
            password="test-password",
            role=CustomUser.Role.CHILD_USER,
            parent_profile=self.parent_user,
            created_by=self.parent_user,
        )
        production_user = CustomUser.objects.create_user(
            email="device-lookup-production@example.com",
            password="test-password",
            role=CustomUser.Role.PRODUCTION,
        )

        for user in (child_user, production_user):
            with self.subTest(role=user.role):
                response = self.post_lookup(
                    {"serial_number": "anything"},
                    user=user,
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.data["message"],
                    "Only parent users can check device serial numbers.",
                )

    def test_requires_a_serial_number(self):
        response = self.post_lookup({}, self.parent_user)

        self.assertEqual(response.status_code, 400)
        self.assertIn("serial_number", response.data["data"])


class DeviceConfigViewTests(TestCase):

    def setUp(self):
        self.factory = APIRequestFactory()
        self.parent = self.create_user(
            "device-config-parent@example.com",
            CustomUser.Role.PARENT_USER,
            district="North",
        )
        self.target = self.create_device(
            "config-target",
            "receiver",
            self.parent.user_profile,
        )
        self.incoming = self.create_device(
            "config-source",
            "transmitter",
            self.parent.user_profile,
        )
        self.outgoing = self.create_device(
            "config-destination",
            "pump_controller",
            self.parent.user_profile,
        )
        tank = Tank.objects.create(
            name="Config tank",
            user_profile=self.parent.user_profile,
            capacity_litres=500,
        )
        TankDevice.objects.create(tank=tank, device=self.target)
        TankRoute.objects.create(
            tank=tank,
            source=self.incoming,
            destination=self.target,
            direction="uplink",
            hop_order=0,
        )
        TankRoute.objects.create(
            tank=tank,
            source=self.target,
            destination=self.outgoing,
            direction="downlink",
            hop_order=0,
        )
        self.tank = tank

    @staticmethod
    def create_user(email, role, **extra):
        user = CustomUser.objects.create_user(
            email=email,
            password="test-password",
            role=role,
            **extra,
        )
        if role == CustomUser.Role.PARENT_USER:
            profile = user.user_profile
            profile.district = extra.get("district", "")
            profile.save(update_fields=["district"])
        return user

    @staticmethod
    def create_device(serial_number, device_type, profile):
        return Devices.objects.create(
            serial_number=serial_number,
            device_type=device_type,
            user_profile=profile,
            secert_code=serial_number[:10],
        )

    def post_config(self, user, serial_number):
        request = self.factory.post(
            "/AQUACOMMUNICA/apk/device-config/",
            {"serial_number": serial_number},
            format="json",
        )
        force_authenticate(request, user=user)
        return DeviceConfigDetailsView.as_view()(request)

    def test_parent_receives_tanks_and_incoming_outgoing_devices(self):
        response = self.post_config(self.parent, "config-target")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["tank_count"], 1)
        self.assertEqual(
            response.data["data"]["tanks"],
            [{"id": self.tank.id, "name": "Config tank"}],
        )
        self.assertEqual(response.data["data"]["incoming_device_count"], 1)
        self.assertEqual(
            response.data["data"]["incoming_devices"],
            [{"serial_number": "config-source", "device_type": "transmitter"}],
        )
        self.assertEqual(response.data["data"]["outgoing_device_count"], 1)
        self.assertEqual(
            response.data["data"]["outgoing_devices"],
            [{"serial_number": "config-destination", "device_type": "pump_controller"}],
        )

    def test_executive_is_limited_to_matching_district(self):
        executive = self.create_user(
            "device-config-executive@example.com",
            CustomUser.Role.EXECUTIVE,
            district="North",
        )
        south_parent = self.create_user(
            "device-config-south@example.com",
            CustomUser.Role.PARENT_USER,
            district="South",
        )
        self.create_device("south-device", "receiver", south_parent.user_profile)

        self.assertEqual(
            self.post_config(executive, "config-target").status_code,
            200,
        )
        self.assertEqual(
            self.post_config(executive, "south-device").status_code,
            404,
        )

    def test_technician_can_check_any_user_profile(self):
        technician = self.create_user(
            "device-config-technician@example.com",
            CustomUser.Role.TECHNICIAN,
        )

        response = self.post_config(technician, "config-target")

        self.assertEqual(response.status_code, 200)

    def test_dealer_can_check_only_dealer_client_profiles(self):
        dealer = self.create_user(
            "device-config-dealer@example.com",
            CustomUser.Role.DEALER,
        )
        dealer_parent = self.create_user(
            "device-config-dealer-parent@example.com",
            CustomUser.Role.PARENT_USER,
        )
        dealer_parent.user_profile.dealer = dealer
        dealer_parent.user_profile.client_type = UserProfile.ClientType.DEALER
        dealer_parent.user_profile.save(update_fields=["dealer", "client_type"])
        self.create_device("dealer-device", "receiver", dealer_parent.user_profile)

        self.assertEqual(
            self.post_config(dealer, "dealer-device").status_code,
            200,
        )
        self.assertEqual(
            self.post_config(dealer, "config-target").status_code,
            404,
        )

    def test_dealer_executive_can_check_only_matching_dealer_and_district(self):
        dealer = self.create_user(
            "device-config-exec-dealer@example.com",
            CustomUser.Role.DEALER,
        )
        executive = self.create_user(
            "device-config-dealer-executive@example.com",
            CustomUser.Role.DEALER_EXECUTIVE,
            dealer=dealer,
            district="North",
        )
        matching_parent = self.create_user(
            "device-config-matching-parent@example.com",
            CustomUser.Role.PARENT_USER,
        )
        matching_parent.user_profile.dealer = dealer
        matching_parent.user_profile.district = "North"
        matching_parent.user_profile.save(update_fields=["dealer", "district"])
        self.create_device(
            "dealer-exec-device",
            "receiver",
            matching_parent.user_profile,
        )

        wrong_district_parent = self.create_user(
            "device-config-wrong-district-parent@example.com",
            CustomUser.Role.PARENT_USER,
        )
        wrong_district_parent.user_profile.dealer = dealer
        wrong_district_parent.user_profile.district = "South"
        wrong_district_parent.user_profile.save(update_fields=["dealer", "district"])
        self.create_device(
            "dealer-exec-south-device",
            "receiver",
            wrong_district_parent.user_profile,
        )

        other_dealer = self.create_user(
            "device-config-other-dealer@example.com",
            CustomUser.Role.DEALER,
        )
        other_parent = self.create_user(
            "device-config-other-dealer-parent@example.com",
            CustomUser.Role.PARENT_USER,
        )
        other_parent.user_profile.dealer = other_dealer
        other_parent.user_profile.district = "North"
        other_parent.user_profile.save(update_fields=["dealer", "district"])
        self.create_device(
            "other-dealer-exec-device",
            "receiver",
            other_parent.user_profile,
        )

        self.assertEqual(
            self.post_config(executive, "dealer-exec-device").status_code,
            200,
        )
        self.assertEqual(
            self.post_config(executive, "dealer-exec-south-device").status_code,
            404,
        )
        self.assertEqual(
            self.post_config(executive, "other-dealer-exec-device").status_code,
            404,
        )

    def test_unsupported_roles_and_missing_serial_are_rejected(self):
        production = self.create_user(
            "device-config-production@example.com",
            CustomUser.Role.PRODUCTION,
        )
        forbidden_response = self.post_config(production, "config-target")
        self.assertEqual(forbidden_response.status_code, 403)
        child = self.create_user(
            "device-config-child@example.com",
            CustomUser.Role.CHILD_USER,
        )
        self.assertEqual(
            self.post_config(child, "config-target").status_code,
            403,
        )

        request = self.factory.post(
            "/AQUACOMMUNICA/apk/device-config/",
            {},
            format="json",
        )
        force_authenticate(request, user=self.parent)
        invalid_response = DeviceConfigDetailsView.as_view()(request)
        self.assertEqual(invalid_response.status_code, 400)
