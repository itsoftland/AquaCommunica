import logging

from collections.abc import Mapping

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from apps.core.utlis.responses import error_response, success_response
from apps.core.models.audit import AuditLog
from apps.core.utlis.audit import record_audit
from ....serializers.production.device import RegisterDeviceSerializer

log_device = logging.getLogger('aquacommunica.devicelog')



class RegisterDeviceView(APIView):

    permission_classes = [
        IsAuthenticated,
    ]

    def post(self, request):

        user = request.user

        if not user.is_production:

            log_device.info(
                "Device register denied (not production user) | user_id=%s",
                user.pk
            )

            return error_response(
                message="you don't have permission to add device",
                status=status.HTTP_403_FORBIDDEN
            )

        is_bulk = isinstance(request.data, list)
        if not is_bulk and not isinstance(request.data, Mapping):
            return error_response(
                message="Provide a device object or a list of device objects.",
                status=status.HTTP_400_BAD_REQUEST,
            )
        if is_bulk and not request.data:
            return error_response(
                message="Provide at least one device to register.",
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not is_bulk:
            serializer = self._device_serializer(request, request.data)
            if not serializer.is_valid():
                return self._validation_error(user, serializer.errors)

            device_data = self._save_device(request, user, serializer)
            return success_response(
                message="Device registered successfully.",
                data=device_data,
                status=status.HTTP_201_CREATED,
            )

        created = []
        errors = []
        created_uuids = set()

        for index, device_input in enumerate(request.data):
            serializer = self._device_serializer(request, device_input)
            if not serializer.is_valid():
                errors.append({
                    "index": index,
                    "errors": serializer.errors,
                })
                log_device.warning(
                    "Device registration failed validation | user_id=%s "
                    "index=%s errors=%s",
                    user.pk, index, serializer.errors,
                )
                continue

            device_uuid = serializer.validated_data["uuid"]
            if device_uuid in created_uuids:
                errors.append({
                    "index": index,
                    "errors": {
                        "uuid": ["UUID duplicates an earlier device in this request."]
                    },
                })
                continue

            try:
                device_data = self._save_device(request, user, serializer)
            except IntegrityError:
                errors.append({
                    "index": index,
                    "errors": {
                        "device": [
                            "A device with this serial number or UUID already exists."
                        ]
                    },
                })
                continue

            created.append(device_data)
            created_uuids.add(device_uuid)

        result = {
            "created": created,
            "errors": errors,
        }
        if errors:
            if created:
                return error_response(
                    message="Some devices could not be registered.",
                    data=result,
                    status=status.HTTP_207_MULTI_STATUS,
                )
            return error_response(
                message="No devices were registered.",
                data=result,
                status=status.HTTP_400_BAD_REQUEST,
            )

        return success_response(
            message="Devices registered successfully.",
            data=result,
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def _device_serializer(request, data):
        return RegisterDeviceSerializer(
            data=data,
            context={"request": request},
        )

    @staticmethod
    def _validation_error(user, errors):
        log_device.warning(
            "Device registration failed validation | user_id=%s errors=%s",
            user.pk, errors,
        )
        return error_response(
            message="Device registration failed.",
            data=errors,
            status=status.HTTP_400_BAD_REQUEST,
        )

    @staticmethod
    def _save_device(request, user, serializer):
        with transaction.atomic():
            device = serializer.save()
            audit_data = serializer.data
            device_data = dict(audit_data)
            device_data["uuid"] = serializer.validated_data["uuid"]

            log_device.info(
                "Device registered | user_id=%s device_id=%s serial=%s",
                user.pk, device.pk, device.serial_number,
            )
            record_audit(
                request,
                AuditLog.Action.CREATE,
                user=user,
                instance=device,
                description=f"Device {device.serial_number} registered",
                new_values=audit_data,
            )
            return device_data
        