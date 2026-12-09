from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.core.utlis.responses import success_response

from ....serializers.auth import ApkParentUserRegisterSerializer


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