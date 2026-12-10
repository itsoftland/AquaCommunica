from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.core.models.customuser import CustomUser
from apps.core.utlis.responses import error_response, success_response

from ....serializers.customer.device import (
    CheckDeviceSerialSerializer,
    DeviceSerialLookupResponseSerializer,
)
from ....services.device import (
    DeviceAlreadyMappedError,
    DeviceSerialNotFoundError,
    get_available_device_by_serial_number,
)


class CheckDeviceSerialView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.user.role != CustomUser.Role.PARENT_USER:
            return error_response(
                "Only parent users can check device serial numbers.",
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CheckDeviceSerialSerializer(data=request.data)
        if not serializer.is_valid():
            return error_response(
                "Invalid device lookup request.",
                data=serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            device = get_available_device_by_serial_number(
                serializer.validated_data["serial_number"]
            )
        except DeviceSerialNotFoundError:
            return error_response(
                "Device serial number is invalid.",
                status=status.HTTP_404_NOT_FOUND,
            )
        except DeviceAlreadyMappedError:
            return error_response(
                "Device is already mapped to a user or dealer.",
                status=status.HTTP_409_CONFLICT,
            )

        response_serializer = DeviceSerialLookupResponseSerializer(device)
        return success_response(
            "Device serial number is valid and available.",
            response_serializer.data,
            status=status.HTTP_200_OK,
        )