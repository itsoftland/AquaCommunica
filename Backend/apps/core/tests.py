from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.exceptions import custom_exception_handler
from apps.core.middleware import ServerErrorLogMiddleware
from apps.core.models.audit import ErrorLog
from apps.core.models.customuser import CustomUser
from apps.core.models.device import Devices, DeviceType
from apps.core.models.profiles import UserProfile
from apps.core.models.tank import Tank, TankStatus
from apps.core.permissions import IsSuperAdmin, LicensePermission
from apps.core.serializers.auth import LoginSerializer, UserRegisterSerializer
from apps.core.serializers.tank import TankDeviceConfigSerializer
from apps.core.services.users import user_list
from apps.core.views.license.license_server import (
    RegisterUserProfileWithLicenseServer,
    SyncUserProfileLicenseConfirm,
)
from apps.core.views.web.profile import ListUserProfiles, UserProfileDetailes
from apps.core.views.web.error_logs import ErrorLogListView


def make_user(email, role, **extra):
    return CustomUser.objects.create_user(email=email, password="pw12345!x", role=role, **extra)


def request_for(user):
    request = APIRequestFactory().get("/")
    request.user = user
    return request


class LoginSerializerTests(TestCase):

    def test_existing_login_still_creates_session_tokens(self):
        user = make_user(
            "serializer-login@example.com",
            CustomUser.Role.PRODUCTION,
            is_verified=True,
        )
        serializer = LoginSerializer(data={
            "email": user.email,
            "password": "pw12345!x",
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["user"].pk, user.pk)
        self.assertIn("access", serializer.validated_data)
        self.assertIn("refresh", serializer.validated_data)
        user.refresh_from_db()
        self.assertIsNotNone(user.session_id)


class ErrorLogCaptureTests(TestCase):

    def test_api_4xx_exception_is_saved_without_request_payload(self):
        request = APIRequestFactory().post(
            "/AQUACOMMUNICA/web/core/create-user/",
            {"password": "do-not-store"},
            format="json",
        )
        response = custom_exception_handler(
            ValidationError({"email": ["Invalid email."]}),
            {"request": request},
        )
        ServerErrorLogMiddleware(
            lambda req: HttpResponse(status=400)
        )(request)

        self.assertEqual(response.status_code, 400)
        log = ErrorLog.objects.get()
        self.assertEqual(log.status_code, 400)
        self.assertEqual(log.path, request.path)
        self.assertIn("Invalid email", log.error_message)
        self.assertNotIn("do-not-store", log.error_message)
        self.assertEqual(ErrorLog.objects.count(), 1)

    def test_middleware_saves_api_4xx_and_any_5xx_response(self):
        api_request = APIRequestFactory().get("/AQUACOMMUNICA/web/core/missing/")
        api_response = ServerErrorLogMiddleware(
            lambda request: HttpResponse(status=404)
        )(api_request)
        web_request = APIRequestFactory().get("/AQUACOMMUNICA/dashboard/")
        web_response = ServerErrorLogMiddleware(
            lambda request: HttpResponse(status=500)
        )(web_request)

        self.assertEqual(api_response.status_code, 404)
        self.assertEqual(web_response.status_code, 500)
        self.assertEqual(
            list(ErrorLog.objects.order_by("status_code").values_list("status_code", flat=True)),
            [404, 500],
        )

    def test_middleware_does_not_save_non_api_4xx(self):
        request = APIRequestFactory().get("/AQUACOMMUNICA/missing-page/")
        ServerErrorLogMiddleware(
            lambda req: HttpResponse(status=404)
        )(request)

        self.assertFalse(ErrorLog.objects.exists())

    def test_unhandled_exception_is_saved_and_re_raised(self):
        request = APIRequestFactory().get("/AQUACOMMUNICA/dashboard/")

        def raise_view_error(req):
            raise RuntimeError("view failed")

        middleware = ServerErrorLogMiddleware(
            raise_view_error
        )

        with self.assertRaisesRegex(RuntimeError, "view failed"):
            middleware(request)

        log = ErrorLog.objects.get()
        self.assertEqual(log.status_code, 500)
        self.assertEqual(log.error_type, "RuntimeError")
        self.assertIn("view failed", log.traceback_text)

    def test_superadmin_only_api_access(self):
        superadmin = make_user("errors-sa@x.com", CustomUser.Role.SUPERADMIN)
        executive = make_user("errors-exec@x.com", CustomUser.Role.EXECUTIVE)
        ErrorLog.objects.create(
            status_code=500,
            method="GET",
            path="/AQUACOMMUNICA/web/core/test/",
            error_type="RuntimeError",
            error_message="example",
        )

        request = APIRequestFactory().get("/")
        force_authenticate(request, user=superadmin)
        response = ErrorLogListView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["total"], 1)

        request = APIRequestFactory().get("/")
        force_authenticate(request, user=executive)
        response = ErrorLogListView.as_view()(request)
        self.assertEqual(response.status_code, 403)

    def test_error_logs_page_route_renders(self):
        response = self.client.get("/AQUACOMMUNICA/error-logs/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Error Logs")


class PermissionTests(TestCase):

    def test_is_superadmin_rejects_anonymous(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertFalse(IsSuperAdmin().has_permission(request_for(AnonymousUser()), None))

    def test_is_superadmin_by_role(self):
        sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=sa)
        self.assertTrue(IsSuperAdmin().has_permission(request_for(sa), None))
        self.assertFalse(IsSuperAdmin().has_permission(request_for(admin), None))

    def test_license_rejects_anonymous(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertFalse(LicensePermission().has_permission(request_for(AnonymousUser()), None))

    def test_license_superadmin_always_allowed(self):
        sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        self.assertTrue(LicensePermission().has_permission(request_for(sa), None))

    def test_license_expired_and_deactivated_block_user_admin_and_children(self):
        sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=sa)
        child = make_user("c@x.com", CustomUser.Role.PARENT_USER, created_by=admin, user_admin=admin)
        profile = admin.user_profile
        perm = LicensePermission()

        # profiles start inactive until licensed
        self.assertFalse(perm.has_permission(request_for(admin), None))
        profile.is_profile_active = True
        profile.save()
        admin.refresh_from_db()
        self.assertTrue(perm.has_permission(request_for(admin), None))

        profile.validity_to_date = timezone.now().date() - timedelta(days=1)
        profile.save()
        for u in (admin, child):
            u.refresh_from_db()
            self.assertFalse(perm.has_permission(request_for(u), None))

        profile.validity_to_date = None
        profile.is_profile_active = False
        profile.save()
        child.refresh_from_db()
        self.assertFalse(perm.has_permission(request_for(child), None))


class ExecutiveLicenseRegistrationTests(TestCase):

    def setUp(self):
        self.executive = make_user("executive@x.com", CustomUser.Role.EXECUTIVE)
        self.customer = make_user(
            "customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.executive,
        )
        self.profile = self.customer.user_profile

    @patch("apps.core.views.license.license_server.register_with_license_server")
    def test_executive_can_register_license_for_company_they_created(self, register):
        register.return_value = {"success": True, "customer_id": "ABC123"}
        request = APIRequestFactory().post("/")
        force_authenticate(request, user=self.executive)

        response = RegisterUserProfileWithLicenseServer.as_view()(
            request,
            pk=self.profile.pk,
        )

        self.assertEqual(response.status_code, 200)
        register.assert_called_once_with(self.profile)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.profile_id, "ABC123")

    @patch("apps.core.views.license.license_server.register_with_license_server")
    def test_executive_cannot_register_company_created_by_another_user(self, register):
        other_executive = make_user("other-executive@x.com", CustomUser.Role.EXECUTIVE)
        other_customer = make_user(
            "other-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=other_executive,
        )
        request = APIRequestFactory().post("/")
        force_authenticate(request, user=self.executive)

        response = RegisterUserProfileWithLicenseServer.as_view()(
            request,
            pk=other_customer.user_profile.pk,
        )

        self.assertEqual(response.status_code, 403)
        register.assert_not_called()


class LicenseSyncConfirmTests(TestCase):

    def setUp(self):
        self.executive = make_user("sync-executive@x.com", CustomUser.Role.EXECUTIVE)
        self.customer = make_user(
            "sync-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.executive,
        )
        self.profile = self.customer.user_profile
        self.profile.profile_id = "ABC123"
        self.profile.save()

    @patch("apps.core.views.license.license_server.fetch_user_profile_from_license_server")
    def test_confirm_sync_uses_current_parent_child_relationships(self, fetch_profile):
        fetch_profile.return_value = {
            "success": True,
            "data": {
                "Authenticationstatus": "Approve",
                "NumberOfLicence": 100,
                "PalmtecCount": 10,
                "TotalUserCount": 1,
                "PremiumUserCount": 1,
                "IntermediateUserCount": 0,
                "ProductFromDate": "2026-01-01 00:00:00",
                "ProductToDate": "2027-01-01 00:00:00",
                "ProductRegistrationId": 10,
                "UniqueIDentifier": "license-device",
            },
        }
        request = APIRequestFactory().post("/")
        force_authenticate(request, user=self.executive)

        response = SyncUserProfileLicenseConfirm.as_view()(
            request,
            pk=self.profile.pk,
        )

        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.authentication_status, UserProfile.AuthStatus.APPROVED)
        self.assertEqual(self.profile.total_user_count, 1)
        self.assertTrue(self.profile.is_profile_active)


class ExecutiveCustomerLocationTests(TestCase):

    def test_customer_and_profile_inherit_executive_state_and_district(self):
        executive = make_user(
            "location-executive@x.com",
            CustomUser.Role.EXECUTIVE,
            state="Maharashtra",
            district="Pune",
        )
        request = APIRequestFactory().post("/")
        request.user = executive
        serializer = UserRegisterSerializer(
            data={
                "email": "location-customer@x.com",
                "password": "pw12345!x",
                "password_confirm": "pw12345!x",
                "role": CustomUser.Role.PARENT_USER,
                "state": "Different State",
                "district": "Different District",
            },
            context={"request": request},
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)

        customer = serializer.save()

        self.assertEqual(customer.state, executive.state)
        self.assertEqual(customer.district, executive.district)
        self.assertEqual(customer.user_profile.state, executive.state)
        self.assertEqual(customer.user_profile.district, executive.district)


class ExecutiveUserListTests(TestCase):

    def test_executive_sees_all_parent_users_with_matching_profile_district(self):
        executive = make_user(
            "list-executive@x.com",
            CustomUser.Role.EXECUTIVE,
            district="Pune",
        )
        other_executive = make_user(
            "other-list-executive@x.com",
            CustomUser.Role.EXECUTIVE,
            district="Mumbai",
        )
        matching_customer = make_user(
            "matching-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=other_executive,
        )
        mismatched_customer = make_user(
            "mismatched-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=executive,
        )
        matching_customer.user_profile.district = "Pune"
        matching_customer.user_profile.save(update_fields=["district"])
        mismatched_customer.user_profile.district = "Mumbai"
        mismatched_customer.user_profile.save(update_fields=["district"])

        listed_ids = set(user_list(executive).values_list("id", flat=True))

        self.assertEqual(listed_ids, {matching_customer.id})


class SuperAdminCustomerListTests(TestCase):

    def test_superadmin_lists_all_direct_profiles_and_opens_them(self):
        superadmin = make_user("customer-list-sa@x.com", CustomUser.Role.SUPERADMIN)
        executive = make_user(
            "customer-list-exec@x.com",
            CustomUser.Role.EXECUTIVE,
            created_by=superadmin,
        )
        dealer = make_user(
            "customer-list-dealer@x.com",
            CustomUser.Role.DEALER,
            created_by=superadmin,
        )
        executive_customer = make_user(
            "executive-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=executive,
        )
        dealer_customer = make_user(
            "dealer-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=dealer,
        )
        dealer_customer.user_profile.client_type = UserProfile.ClientType.DEALER
        dealer_customer.user_profile.save(update_fields=["client_type"])
        dealer_direct_customer = make_user(
            "dealer-direct-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=dealer,
        )
        superadmin_customer = make_user(
            "superadmin-customer@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=superadmin,
        )

        list_request = APIRequestFactory().get("/")
        force_authenticate(list_request, user=superadmin)
        list_response = ListUserProfiles.as_view()(list_request)
        self.assertEqual(list_response.status_code, 200)
        profile_ids = {
            profile["id"] for profile in list_response.data["data"]["results"]
        }
        self.assertIn(executive_customer.user_profile.id, profile_ids)
        self.assertIn(superadmin_customer.user_profile.id, profile_ids)
        self.assertIn(dealer_direct_customer.user_profile.id, profile_ids)
        self.assertNotIn(dealer_customer.user_profile.id, profile_ids)

        request = APIRequestFactory().get("/")
        force_authenticate(request, user=superadmin)
        response = UserProfileDetailes.as_view()(
            request,
            pk=executive_customer.user_profile.pk,
        )
        self.assertEqual(response.status_code, 200)


class TankDeviceConfigSerializerTests(TestCase):

    def setUp(self):
        sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        self.admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=sa)
        self.profile = self.admin.user_profile
        mk = lambda sn, t: Devices.objects.create(
            serial_number=sn,
            device_type=t,
            user_profile=self.profile,
            secert_code="tanktest1",
        )
        self.tx = mk("TX1", DeviceType.TRANSMITTER)
        self.gw = mk("GW1", DeviceType.GATEWAY)
        self.rx = mk("RX1", DeviceType.RECEIVER)
        self.pc = mk("PC1", DeviceType.PUMP_CONTROLLER)
        self.tank = Tank.objects.create(
            name="T", user_profile=self.profile, capacity_litres=1000, created_by=self.admin,
        )

    def payload(self, **over):
        data = {
            "requirements": {"transmitter": 1, "gateway": 1, "receiver": 1, "pump_controller": 1},
            "devices": {
                "transmitter": [self.tx.id], "gateway": [self.gw.id],
                "receiver": [self.rx.id], "pump_controller": [self.pc.id],
            },
            "uplink": [self.tx.id, self.gw.id],
            "downlink": [self.rx.id, self.pc.id],
        }
        data.update(over)
        return data

    def run_serializer(self, data):
        s = TankDeviceConfigSerializer(data=data, context={"tank": self.tank})
        return s, s.is_valid()

    def test_valid_config(self):
        _, ok = self.run_serializer(self.payload())
        self.assertTrue(ok)

    def test_unknown_chain_device_is_validation_error_not_crash(self):
        s, ok = self.run_serializer(self.payload(uplink=[self.tx.id, 99999]))
        self.assertFalse(ok)
        s, ok = self.run_serializer(self.payload(downlink=[99998, self.pc.id]))
        self.assertFalse(ok)


class TankToggleStatusTests(TestCase):

    def setUp(self):
        from rest_framework.test import APIClient
        from rest_framework_simplejwt.tokens import RefreshToken
        sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        self.admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=sa)
        self.admin.session_id = "s1"
        self.admin.save(update_fields=["session_id"])
        token = RefreshToken.for_user(self.admin)
        token["session_id"] = "s1"
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
        profile = self.admin.user_profile
        profile.is_profile_active = True
        profile.validity_to_date = timezone.localdate() + timedelta(days=30)
        profile.save()
        self.tank = Tank.objects.create(
            name="T", user_profile=self.admin.user_profile, capacity_litres=1000,
            low_level_thresholds=20, high_level_thresholds=90, created_by=self.admin,
        )

    def activate_at(self, level):
        Tank.objects.filter(pk=self.tank.pk).update(current_level_precent=level, is_active=False)
        res = self.client.post(f"/AQUACOMMUNICA/web/core/tank-active-toggle/{self.tank.pk}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.tank.refresh_from_db()
        return self.tank.status

    def test_status_uses_tank_thresholds(self):
        self.assertEqual(self.activate_at(95), TankStatus.OVERFLOW)
        self.assertEqual(self.activate_at(50), TankStatus.NORMAL)
        self.assertEqual(self.activate_at(15), TankStatus.LOW)
        self.assertEqual(self.activate_at(5), TankStatus.CRITICAL)


class LicenseValidityMiddlewareTests(TestCase):
    URL = "/AQUACOMMUNICA/web/core/user-profile/"

    def setUp(self):
        from rest_framework.test import APIClient
        self.APIClient = APIClient
        self.sa = make_user("sa@x.com", CustomUser.Role.SUPERADMIN)
        self.dealer = make_user("d@x.com", CustomUser.Role.DEALER, created_by=self.sa)
        self.admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=self.sa)
        self.parent = make_user("p@x.com", CustomUser.Role.PARENT_USER, created_by=self.admin, user_admin=self.admin)
        self.child = make_user("c@x.com", CustomUser.Role.CHILD_USER, created_by=self.admin, user_admin=self.admin)

    def client_for(self, user):
        from rest_framework_simplejwt.tokens import RefreshToken
        user.session_id = "s1"
        user.save(update_fields=["session_id"])
        token = RefreshToken.for_user(user)
        token["session_id"] = "s1"
        client = self.APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
        return client

    def set_license(self, profile, active=True, days=30):
        profile.is_profile_active = active
        profile.validity_to_date = timezone.localdate() + timedelta(days=days) if days is not None else None
        profile.save()

    def status(self, user, url=None):
        return self.client_for(user).get(url or self.URL).status_code

    def test_valid_license_passes_for_all_roles(self):
        self.set_license(self.admin.user_profile)
        self.set_license(self.dealer.dealer_profile)
        for u in (self.admin, self.parent, self.child, self.dealer):
            self.assertEqual(self.status(u), 200, u.role)

    def test_blocked_when_inactive_expired_or_missing_validity(self):
        for kwargs in ({"active": False}, {"days": -1}, {"days": None}):
            self.set_license(self.admin.user_profile, **kwargs)
            self.set_license(self.dealer.dealer_profile, **kwargs)
            for u in (self.admin, self.parent, self.child, self.dealer):
                self.assertEqual(self.status(u), 403, (u.role, kwargs))

    def test_children_follow_their_admins_license(self):
        self.set_license(self.admin.user_profile, days=-1)
        res = self.client_for(self.child).get(self.URL)
        self.assertEqual(res.status_code, 403)
        self.assertFalse(res.json()["success"])

    def test_superadmin_not_checked_and_logout_stays_open(self):
        self.assertEqual(self.status(self.sa), 200)
        self.set_license(self.admin.user_profile, days=-1)
        res = self.client_for(self.admin).post(
            "/AQUACOMMUNICA/web/core/logout/", {"refresh": "x"}, format="json"
        )
        self.assertNotIn("license", str(res.json().get("message", "")).lower())

    def test_no_or_bad_token_left_to_drf(self):
        self.assertEqual(self.APIClient().get(self.URL).status_code, 401)
        client = self.APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(client.get(self.URL).status_code, 401)

    def test_users_of_deactivated_dealer_blocked(self):
        self.set_license(self.admin.user_profile)
        self.admin.dealer = self.dealer
        self.admin.save()
        self.assertEqual(self.status(self.child), 200)
        self.dealer.is_active = False
        self.dealer.save()
        for u in (self.admin, self.parent, self.child):
            self.assertEqual(self.status(u), 403, u.role)


class SingleParentUserTests(TestCase):
    """A user admin may own only one parent user."""

    def _payload(self, email, role):
        return {"email": email, "password": "pw12345!x", "password_confirm": "pw12345!x", "role": role}

    def test_second_parent_rejected_child_allowed(self):
        from rest_framework.exceptions import ValidationError
        from apps.core.serializers.auth import UserRegisterSerializer

        admin = make_user("ua@x.com", CustomUser.Role.USER_ADMIN, created_by=None)
        profile = admin.user_profile
        profile.parent_user_count = 5
        profile.child_user_count = 5
        profile.save()

        def create(email, role):
            s = UserRegisterSerializer(data=self._payload(email, role), context={"request": request_for(admin)})
            s.is_valid(raise_exception=True)
            return s.save()

        create("p1@x.com", "parent_user")
        with self.assertRaises(ValidationError):
            create("p2@x.com", "parent_user")
        create("c1@x.com", "child_user")


class PromoteChildOnParentRemovalTests(TestCase):

    def setUp(self):
        self.superadmin = make_user("sa-promote@x.com", CustomUser.Role.SUPERADMIN)
        self.dealer = make_user(
            "dealer-promote@x.com",
            CustomUser.Role.DEALER,
            created_by=self.superadmin,
        )
        self.parent = make_user(
            "parent-promote@x.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.superadmin,
            dealer=self.dealer,
        )
        self.c1 = make_user(
            "child-one@x.com",
            CustomUser.Role.CHILD_USER,
            created_by=self.parent,
            parent_profile=self.parent,
        )
        self.c2 = make_user(
            "child-two@x.com",
            CustomUser.Role.CHILD_USER,
            created_by=self.parent,
            parent_profile=self.parent,
        )
        self.profile = self.parent.user_profile
        self.device = Devices.objects.create(
            serial_number="PROMOTED-PARENT-DEVICE",
            user_profile=self.profile,
            secert_code="parentdev1",
        )

    def test_candidates_include_all_children(self):
        from apps.core.services.users import promotion_candidates
        self.c2.is_active = False
        self.c2.save()
        self.assertCountEqual(
            list(promotion_candidates(self.parent)),
            [self.c1, self.c2],
        )

    def test_superadmin_selects_child_and_parent_profile_moves_before_delete(self):
        from rest_framework.test import APIClient
        from django.urls import reverse

        client = APIClient()
        client.force_authenticate(self.superadmin)
        url = reverse("user_hard_delete", args=[self.parent.pk])

        response = client.delete(url)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()["data"]["requires_child_selection"])
        self.assertCountEqual(
            [child["id"] for child in response.json()["data"]["children"]],
            [self.c1.pk, self.c2.pk],
        )
        self.assertTrue(CustomUser.objects.filter(pk=self.parent.pk).exists())

        response = client.delete(url + f"?promote_child_id={self.c2.pk}")
        self.assertEqual(response.status_code, 200, response.content)

        self.c1.refresh_from_db()
        self.c2.refresh_from_db()
        self.profile.refresh_from_db()
        self.device.refresh_from_db()

        self.assertFalse(CustomUser.objects.filter(pk=self.parent.pk).exists())
        self.assertEqual(self.c2.role, CustomUser.Role.PARENT_USER)
        self.assertIsNone(self.c2.parent_profile)
        self.assertEqual(self.c2.created_by_id, self.superadmin.pk)
        self.assertEqual(self.c2.dealer_id, self.dealer.pk)
        self.assertEqual(self.c1.parent_profile_id, self.c2.pk)
        self.assertEqual(self.profile.user_id, self.c2.pk)
        self.assertEqual(self.device.user_profile_id, self.profile.pk)

    def test_parent_promotes_child_and_is_demoted_under_new_parent(self):
        from django.urls import reverse
        from rest_framework.test import APIClient

        self.profile.is_profile_active = True
        self.profile.validity_to_date = timezone.localdate() + timedelta(days=30)
        self.profile.save()

        client = APIClient()
        client.force_authenticate(self.parent)
        response = client.post(reverse("user_promote_child", args=[self.c2.pk]))

        self.assertEqual(response.status_code, 200, response.content)
        self.parent.refresh_from_db()
        self.c1.refresh_from_db()
        self.c2.refresh_from_db()
        self.profile.refresh_from_db()

        self.assertEqual(self.c2.role, CustomUser.Role.PARENT_USER)
        self.assertIsNone(self.c2.parent_profile)
        self.assertEqual(self.parent.role, CustomUser.Role.CHILD_USER)
        self.assertEqual(self.parent.parent_profile_id, self.c2.pk)
        self.assertEqual(self.c1.parent_profile_id, self.c2.pk)
        self.assertEqual(self.profile.user_id, self.c2.pk)


class UserListingTests(TestCase):

    def setUp(self):
        self.superadmin = make_user("list-sa@example.com", CustomUser.Role.SUPERADMIN)
        self.executive = make_user(
            "list-exec@example.com",
            CustomUser.Role.EXECUTIVE,
            created_by=self.superadmin,
        )
        self.dealer = make_user(
            "list-dealer@example.com",
            CustomUser.Role.DEALER,
            created_by=self.superadmin,
        )
        self.production = make_user(
            "list-production@example.com",
            CustomUser.Role.PRODUCTION,
            created_by=self.superadmin,
        )
        self.technician = make_user(
            "list-technician@example.com",
            CustomUser.Role.TECHNICIAN,
            created_by=self.superadmin,
        )
        self.admin_parent = make_user(
            "list-parent-sa@example.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.superadmin,
        )
        self.executive_parent = make_user(
            "list-parent-exec@example.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.executive,
        )
        self.executive_parent.user_profile.client_type = UserProfile.ClientType.DEALER
        self.executive_parent.user_profile.save(update_fields=["client_type"])
        self.dealer_parent = make_user(
            "list-parent-dealer@example.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.dealer,
        )
        self.dealer_non_direct_parent = make_user(
            "list-parent-dealer-nondirect@example.com",
            CustomUser.Role.PARENT_USER,
            created_by=self.dealer,
        )
        self.dealer_non_direct_parent.user_profile.client_type = UserProfile.ClientType.DEALER
        self.dealer_non_direct_parent.user_profile.district = "Other District"
        self.dealer_non_direct_parent.user_profile.save(
            update_fields=["client_type", "district"]
        )
        self.child = make_user(
            "list-child@example.com",
            CustomUser.Role.CHILD_USER,
            created_by=self.admin_parent,
            parent_profile=self.admin_parent,
        )

    def list_users_as(self, user):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user)
        return client.get("/AQUACOMMUNICA/web/core/list-users/")

    def test_superadmin_lists_current_roles_and_serializes_parent_profile(self):
        response = self.list_users_as(self.superadmin)

        self.assertEqual(response.status_code, 200, response.content)
        results = response.json()["data"]["results"]
        self.assertEqual(
            {item["id"] for item in results},
            {
                self.executive.id,
                self.dealer.id,
                self.production.id,
                self.technician.id,
                self.admin_parent.id,
                self.executive_parent.id,
                self.dealer_parent.id,
            },
        )
        self.assertNotIn(
            self.dealer_non_direct_parent.id,
            {item["id"] for item in results},
        )
        parent_result = next(
            item for item in results if item["id"] == self.admin_parent.id
        )
        self.assertIsNone(parent_result["parent_profile"])

    def test_executive_dealer_and_parent_list_their_related_users(self):
        executive_response = self.list_users_as(self.executive)
        dealer_response = self.list_users_as(self.dealer)
        parent_response = self.list_users_as(self.admin_parent)

        self.assertEqual(executive_response.status_code, 200, executive_response.content)
        self.assertEqual(dealer_response.status_code, 200, dealer_response.content)
        self.assertEqual(parent_response.status_code, 200, parent_response.content)
        self.assertCountEqual(
            [item["id"] for item in executive_response.json()["data"]["results"]],
            [
                self.admin_parent.id,
                self.executive_parent.id,
                self.dealer_parent.id,
            ],
        )
        self.assertCountEqual(
            [item["id"] for item in dealer_response.json()["data"]["results"]],
            [
                self.dealer_parent.id,
                self.dealer_non_direct_parent.id,
            ],
        )
        self.assertEqual(
            [item["id"] for item in parent_response.json()["data"]["results"]],
            [self.child.id],
        )


class ParentUserDeviceListingTests(TestCase):

    def setUp(self):
        self.parent = make_user("device-parent@example.com", CustomUser.Role.PARENT_USER)
        self.other_parent = make_user(
            "device-other-parent@example.com",
            CustomUser.Role.PARENT_USER,
        )
        self.device = Devices.objects.create(
            serial_number="PARENT-DEVICE-1",
            user_profile=self.parent.user_profile,
            allocation_status="assigned_to_customer",
            is_active=True,
            secert_code="parentdev2",
        )
        self.other_device = Devices.objects.create(
            serial_number="PARENT-DEVICE-2",
            user_profile=self.other_parent.user_profile,
            allocation_status="assigned_to_customer",
            is_active=True,
            secert_code="parentdev3",
        )

    def test_parent_user_can_list_their_devices_only(self):
        from apps.core.services.devices import get_all_devices

        devices = get_all_devices(request_for(self.parent))

        self.assertEqual(list(devices), [self.device])
