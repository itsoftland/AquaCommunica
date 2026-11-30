import logging

from rest_framework.views import APIView
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated

from django.db.models import Sum

from ...utlis.responses import success_response, error_response
from ...utlis.audit import record_audit
from apps.core.models.audit import AuditLog
from apps.core.serializers.auth import (
    LoginSerializer, 
    UserRegisterSerializer, 
    LogoutSerializer
)
from ...models.customuser import CustomUser
from ...models.profiles import UserProfile, DealerProfile
from ...models.device import Devices, AllocationStatus

log_auth = logging.getLogger('aquacommunica.authlog')


class LoginView(APIView):
    """Authenticate a user and return their profile details with JWT tokens."""

    permission_classes = [AllowAny, ]

    def post(self, request):

        log_auth.info(
            "Initializing login request | email=%s",
            request.data.get("email")
        )

        serilalizer = LoginSerializer(
            data=request.data,
            context={"request": request},
        )

        serilalizer.is_valid(raise_exception=True)

        data = serilalizer.validated_data

        user = data["user"]

        user_details = {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "is_verified": user.is_verified,
        }

        log_auth.info(
            "Login successful | user_id=%s | email=%s | role=%s",
            user.id,
            user.email,
            user.role,
        )

        record_audit(
            request,
            AuditLog.Action.LOGIN,
            user=user,
            instance=user,
            description=f"User {user.email} logged in",
        )

        return success_response(
            "Login successful",
            {
                "user": user_details,
                "tokens": {
                    "refresh": data["refresh"],
                    "access": data["access"],
                },
            },
        )



class ProfileView(APIView):
    """Return the authenticated user's profile details."""

    permission_classes = [IsAuthenticated,]

    def get(self, request):

        user = request.user

        user_details = {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "is_verified": user.is_verified,
        }

        return success_response(
            "You are authenticated",
            {"user": user_details},
        )



class UserRegisterView(APIView):
    """Create a user account and return the new user's details."""

    permission_classes = [IsAuthenticated, ]

    def post(self, request):

        log_auth.info(
            "Initializing user registration request | email=%s",
            request.data.get("email")
        )

        data = request.data

        serializer = UserRegisterSerializer(
            data=data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)

        user = serializer.save()

        log_auth.info(
            "User registration succesfully completed | user id = %s | email=%s | role=%s |",
            user.id,
            user.email,
            user.role,
        )

        record_audit(
            request,
            AuditLog.Action.CREATE,
            user=request.user,
            instance=user,
            description=f"User {user.email} created",
            new_values={"email": user.email, "role": user.role},
        )

        return success_response(
            "User created successfully.",
            {
                "user": {
                    "id": user.id,
                    "email": user.email,
                    "role": user.role,
                    "is_verified": user.is_verified,
                    "created_by": user.created_by.email,
                }
            },
            status=status.HTTP_201_CREATED,
        )



class LogoutView(APIView):
    """Log out the authenticated user by invalidating their refresh token."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        log_auth.info(
            "Logout successful."
        )

        record_audit(
            request,
            AuditLog.Action.LOGOUT,
            user=request.user,
            instance=request.user,
            description=f"User {request.user.email} logged out",
        )
        return success_response("Logout successful.")


class DashboardView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        user = request.user

        SUPER_ADMIN = CustomUser.Role.SUPERADMIN
        USER_ADMIN  = CustomUser.Role.USER_ADMIN
        PRODUCTION  = CustomUser.Role.PRODUCTION
        EXECUTIVE   = CustomUser.Role.EXECUTIVE
        DEALER      = CustomUser.Role.DEALER
        PARENT      = CustomUser.Role.PARENT_USER
        CHILD       = CustomUser.Role.CHILD_USER

        APPROVED   = UserProfile.AuthStatus.APPROVED
        EXPIRED    = UserProfile.AuthStatus.EXPIRED
        PENDING    = UserProfile.AuthStatus.PENDING
        VALIDATING = UserProfile.AuthStatus.VALIDATING
        

        if user.role == SUPER_ADMIN:

            users = CustomUser.objects.exclude(
                role=SUPER_ADMIN
            )

            total_users = users.count()
            total_active_users = users.filter(
                is_active=True
            ).count()
            total_inactive_users = users.filter(
                is_active=False
            ).count()


            customers = UserProfile.objects

            total_customers = customers.count()
            total_validated_customers = customers.filter(
                authentication_status=APPROVED
            ).count()
            total_invalidated_customers = customers.filter(
                authentication_status__in=[
                    PENDING,
                    VALIDATING,
                ]
            ).count()
            total_expired_customers = customers.filter(
                authentication_status=EXPIRED
            ).count()


            dealers = DealerProfile.objects

            total_dealers = dealers.count()
            total_validated_dealers = dealers.filter(
                authentication_status=APPROVED
            ).count()
            total_invalidated_dealers = dealers.filter(
                authentication_status__in=[
                    PENDING,
                    VALIDATING,
                ]
            ).count()
            total_expired_dealers = dealers.filter(
                authentication_status=EXPIRED
            ).count()

            device_bq = Devices.objects.select_related(
                'user_profile',
                'dealer_profile',
                'created_by',
            )

            total_devices = device_bq.all().count()
            devices_in_stock = device_bq.filter(
                allocation_status=AllocationStatus.STOCK
            ).count()
            devices_assign_to_customer = device_bq.filter(
                allocation_status=AllocationStatus.CUSTOMER
            ).count()
            devices_assign_to_dealer = device_bq.filter(
                allocation_status=AllocationStatus.DEALER
            ).count()


            return success_response(
                message="Dashboard stats fetched successfully",
                data={
                    "users": {
                        "total": total_users,
                        "active": total_active_users,
                        "inactive": total_inactive_users,
                    },
                    "customers": {
                        "total": total_customers,
                        "validated": total_validated_customers,
                        "invalidated": total_invalidated_customers,
                        "expired": total_expired_customers,
                    },
                    "dealers": {
                        "total": total_dealers,
                        "validated": total_validated_dealers,
                        "invalidated": total_invalidated_dealers,
                        "expired": total_expired_dealers,
                    },
                    "devices": {
                        "total": total_devices,
                        "in_stock": devices_in_stock,
                        "assigned_to_customer": devices_assign_to_customer,
                        "assigned_to_dealer": devices_assign_to_dealer
                    }
                },
            )

        if user.role in [
            DEALER,
            EXECUTIVE
        ]:

            customers = UserProfile.objects

            total_customers = customers.filter(
                created_by=user
            ).count()
            total_validated_customers = customers.filter(
                authentication_status=APPROVED,
                created_by=user
            ).count()
            total_invalidated_customers = customers.filter(
                authentication_status__in=[
                    PENDING,
                    VALIDATING,
                ],
                created_by=user
            ).count()
            total_expired_customers = customers.filter(
                authentication_status=EXPIRED,
                created_by=user
            ).count()

            if user.role == DEALER:

                profile = getattr(user, 'dealer_profile', None)

                if profile is None:
                    return error_response(
                        message="Dealer profile not found",
                        status=status.HTTP_404_NOT_FOUND,
                    )

                total_license_unit = profile.total_licence_unit
                total_users_slot_available = profile.total_user_count
                total_parent_user_slot_available = profile.parent_user_count
                total_child_user_slot_available = profile.child_user_count
                total_device_slot_available = profile.total_device_count
                validity_date = profile.validity_to_date

                device_bq = Devices.objects.select_related(
                    'user_profile',
                    'dealer_profile',
                    'created_by',
                )
                assigned_device_count = device_bq.filter(
                    dealer_profile=user.dealer_profile
                ).count()

                user_profile_bq = UserProfile.objects.select_related(
                    'dealer',
                    'created_by'
                ).prefetch_related(
                    'user'
                )

                customers_created_by_dealer = user_profile_bq.filter(
                    dealer=user.dealer_profile.user
                )

                total_licence_unit = customers_created_by_dealer.aggregate(
                    total=Sum('total_licence_unit')
                )['total'] or 0

                total_user = customers_created_by_dealer.aggregate(
                    total=Sum('total_user_count')
                )['total'] or 0

                total_parent = customers_created_by_dealer.aggregate(
                    total=Sum('parent_user_count')
                )['total'] or 0

                total_child = customers_created_by_dealer.aggregate(
                    total=Sum('child_user_count')
                )['total'] or 0

                total_device = customers_created_by_dealer.aggregate(
                    total=Sum('total_device_count')
                )['total'] or 0

    
                total_users_slot_remaning = (total_users_slot_available - total_user)
                total_parent_user_slot_remaning = (total_parent_user_slot_available - total_parent)
                total_child_user_slot_remaning = (total_child_user_slot_available - total_child)
                total_device_slot_remaning = (total_device_slot_available - total_device)
                total_license_unit_remaning = (total_license_unit - total_licence_unit)

                profile_data = {
                    "total_license_unit": total_license_unit,
                    "total_users_slot_available": total_users_slot_available,
                    "parent_user_slot_available": total_parent_user_slot_available,
                    "child_user_slot_available": total_child_user_slot_available,
                    "device_slot_available": total_device_slot_available,
                    "total_license_unit_remaining": total_license_unit_remaning,
                    "total_users_slot_remaining": total_users_slot_remaning,
                    "parent_user_slot_remaining": total_parent_user_slot_remaning,
                    "child_user_slot_remaining": total_child_user_slot_remaning,
                    "device_slot_remaining": total_device_slot_remaning,
                    "validity_date": validity_date,
                }
            else:
                profile_data = {}

            return success_response(
                message="Dashboard stats fetched successfully",
                data={
                    "customers": {
                        "total": total_customers,
                        "validated": total_validated_customers,
                        "invalidated": total_invalidated_customers,
                        "expired": total_expired_customers,
                    },
                    "profile": profile_data,
                },
            )

        if user.role == USER_ADMIN:

            users = CustomUser.objects

            total_users = users.filter(
                role__in=[
                    PARENT,
                    CHILD
                ],
                created_by=user
            ).count()
            total_active_users = users.filter(
                role__in=[
                    PARENT,
                    CHILD
                ],
                created_by=user,
                is_active=True,
            ).count()
            total_parent_user = users.filter(
                role=PARENT,
                created_by=user
            ).count()
            total_child_user = total_users - total_parent_user

            # Reverse OneToOne raises if missing, so default to None
            profile = getattr(user, "user_profile", None)

            if profile is None:
                return error_response(
                    message="User profile not found",
                    status=status.HTTP_404_NOT_FOUND,
                )

            total_license_unit = profile.total_licence_unit
            total_users_slot_available = profile.total_user_count
            total_parent_user_slot_available = min(
                profile.parent_user_count, CustomUser.MAX_PARENT_USERS_PER_ADMIN
            )
            total_child_user_slot_available = profile.child_user_count
            total_device_slot_available = profile.total_device_count
            validity_date = profile.validity_to_date

            device_bq = Devices.objects.select_related(
                'user_profile',
                'dealer_profile',
                'created_by',
            )
            assigned_device_count = device_bq.filter(
                user_profile=user.user_profile
            ).count()


            total_users_slot_remaning = (total_users_slot_available - total_users)
            total_parent_user_slot_remaning = (total_parent_user_slot_available - total_parent_user)
            total_child_user_slot_remaning = (total_child_user_slot_available - total_child_user)
            total_device_slot_remaning = (total_device_slot_available - assigned_device_count)
            total_license_unit_remaning = (total_license_unit - (total_users + assigned_device_count))

            return success_response(
                message="Dashboard stats fetched successfully",
                data={
                    "users": {
                        "total": total_users,
                        "active": total_active_users,
                        "inactive": total_users - total_active_users,
                        "parents": total_parent_user,
                        "children": total_child_user,
                    },
                    "profile": {
                        "total_license_unit": total_license_unit,
                        "total_users_slot_available": total_users_slot_available,
                        "parent_user_slot_available": total_parent_user_slot_available,
                        "child_user_slot_available": total_child_user_slot_available,
                        "device_slot_available": total_device_slot_available,
                        "total_license_unit_remaining": total_license_unit_remaning,
                        "total_users_slot_remaining": total_users_slot_remaning,
                        "parent_user_slot_remaining": total_parent_user_slot_remaning,
                        "child_user_slot_remaining": total_child_user_slot_remaning,
                        "device_slot_remaining": total_device_slot_remaning,
                        "validity_date": validity_date,
                    },
                },
            )
            
        if user.role == PRODUCTION:

            return success_response(
                message="Dashboard stats fetched successfully",
                data={},
            )

        if user.role in [
            PARENT,
            CHILD
        ]:

            main_user = user.user_admin

            if not main_user:

                return error_response(
                    message="dont assigned any user admin. contact admin",
                    status=status.HTTP_404_NOT_FOUND
                )

            profile = main_user.user_profile

            if not profile:

                return error_response(
                    message="we cant any profile with your admin user. contact customer care",
                    status=status.HTTP_404_NOT_FOUND
                )

            validity_date = profile.validity_to_date


            return success_response(
                message="Dashboard stats fetched successfully",
                data={
                    "validity_date": validity_date,
                },
            )