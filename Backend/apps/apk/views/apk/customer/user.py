from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.core.models.customuser import CustomUser
from apps.core.utlis.responses import error_response, success_response

from ....serializers.auth import ApkParentUserRegisterSerializer
from ....serializers.customer.device import (
    ApkDashboardResponseSerializer,
    ApkDashboardUserInfoSerializer,
)
from ....services.dashboard import (
    ParentUserProfileNotFoundError,
    get_apk_dealer_executive_dashboard_devices,
    get_apk_executive_dashboard_devices,
    get_apk_dashboard_data,
)


class CreateParentUserView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ApkParentUserRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        profile = user.user_profile

        return success_response(
            "Parent user created successfully.",
            {
                "user": {
                    "id": user.pk,
                    "email": user.email,
                    "role": user.role,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                },
                "profile": {
                    "id": profile.pk,
                    "first_name": profile.first_name,
                    "last_name": profile.last_name,
                    "phone_number": profile.phone_number,
                    "contact_email": profile.contact_email,
                    "address": profile.address,
                    "state": profile.state,
                    "district": profile.district,
                    "pincode": profile.pincode,
                    "gst_number": profile.gst_number,
                    "client_type": profile.client_type,
                },
            },
            status=status.HTTP_201_CREATED,
        )



class ApkDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if user.role == CustomUser.Role.PARENT_USER:
            parent_user = user
        elif user.role == CustomUser.Role.CHILD_USER:
            parent_user = user.parent_profile
        elif user.role == CustomUser.Role.EXECUTIVE:
            devices = get_apk_executive_dashboard_devices(user)
            serializer = ApkDashboardResponseSerializer({
                "no_of_devices_mapped": len(devices),
                "mapped_devices": devices,
                "tanks": [],
                "user_info": None,
            })
            return success_response(
                "Dashboard data fetched successfully.",
                serializer.data,
                status=status.HTTP_200_OK,
            )
        elif user.role == CustomUser.Role.DEALER_EXECUTIVE:
            devices = get_apk_dealer_executive_dashboard_devices(user)
            serializer = ApkDashboardResponseSerializer({
                "user_info": {
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "email": user.email,
                    "phone_number": None,
                    "state": user.state,
                    "district": user.district,
                    "gst_number": None,
                    "client_type": None,
                    "dealer": user.dealer_id,
                    "validity_from_date": None,
                    "validity_to_date": None,
                },
                "no_of_devices_mapped": len(devices),
                "mapped_devices": devices,
                "tanks": [],
            })
            return success_response(
                "Dashboard data fetched successfully.",
                serializer.data,
                status=status.HTTP_200_OK,
            )
        else:
            serializer = ApkDashboardResponseSerializer({
                "no_of_devices_mapped": 0,
                "mapped_devices": [],
                "tanks": [],
                "user_info": None,
            })
            return success_response(
                "Demo dashboard data fetched successfully.",
                serializer.data,
                status=status.HTTP_200_OK,
            )

        if parent_user is None:
            return error_response(
                "Parent user profile not found.",
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            dashboard_data = get_apk_dashboard_data(parent_user)
        except ParentUserProfileNotFoundError:
            return error_response(
                "Parent user profile not found.",
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = ApkDashboardResponseSerializer({
            "no_of_devices_mapped": len(dashboard_data["devices"]),
            "mapped_devices": dashboard_data["devices"],
            "tanks": dashboard_data["tanks"],
            "user_info": ApkDashboardUserInfoSerializer(
                dashboard_data["profile"]
            ).data,
        })
        return success_response(
            "Dashboard data fetched successfully.",
            serializer.data,
            status=status.HTTP_200_OK,
        )
