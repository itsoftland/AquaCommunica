import logging

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.core.models.audit import AuditLog
from apps.core.models.customuser import CustomUser
from apps.core.serializers.tank import createTankSerislizer
from apps.core.utlis.audit import record_audit
from apps.core.utlis.responses import error_response, success_response


action_log = logging.getLogger("aquacommunica.action.log")


class ApkCreateTankView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        if user.role != CustomUser.Role.PARENT_USER:
            action_log.warning(
                "APK tank creation denied | user_id=%s role=%s",
                user.id,
                user.role,
            )
            return error_response(
                "Only parent users can create tanks.",
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = createTankSerislizer(
            data=request.data,
            context={"request": request},
        )
        if not serializer.is_valid():
            action_log.warning(
                "APK tank creation invalid data | user_id=%s errors=%s",
                user.id,
                serializer.errors,
            )
            return error_response(
                "Invalid data",
                data=serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        tank = serializer.save()
        action_log.info(
            "Tank created through APK | user_id=%s tank_id=%s name=%s",
            user.id,
            tank.id,
            tank.name,
        )
        record_audit(
            request,
            AuditLog.Action.CREATE,
            user=user,
            instance=tank,
            description=f"Tank {tank.name} created through APK",
            new_values={"id": tank.id, "name": tank.name},
        )

        return success_response(
            "Tank added successfully.",
            data={"id": tank.id, "name": tank.name},
            status=status.HTTP_201_CREATED,
        )