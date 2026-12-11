import logging

from django.db import transaction
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.core.models.audit import AuditLog
from apps.core.models.customuser import CustomUser
from apps.core.models.tank import Tank, TankDevice, TankDeviceRequirement, TankRoute
from apps.core.serializers.tank import (
    TankDeviceConfigSerializer,
    createTankSerislizer,
    get_owner_profile,
)
from apps.core.utlis.audit import record_audit
from apps.core.utlis.responses import error_response, success_response


action_log = logging.getLogger("aquacommunica.action.log")
PARENT_USER = CustomUser.Role.PARENT_USER
CHILD_USER = CustomUser.Role.CHILD_USER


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


class ApkTankDeviceConfigView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        user = request.user
        if user.role not in [PARENT_USER, CHILD_USER]:
            return error_response(
                "You do not have permission to view tank devices.",
                status=status.HTTP_403_FORBIDDEN,
            )

        profile = get_owner_profile(user)
        try:
            tank = Tank.objects.get(pk=pk, user_profile=profile)
        except Tank.DoesNotExist:
            return error_response(
                "Tank not found.",
                status=status.HTTP_404_NOT_FOUND,
            )

        links = list(tank.tank_devices.select_related("device"))
        requirements = {
            requirement.device_type: requirement.count
            for requirement in tank.requirements.all()
        }
        devices = {}
        for link in links:
            devices.setdefault(link.device.device_type, []).append({
                "id": link.device_id,
                "serial_number": link.device.serial_number,
            })

        routes = list(tank.routes.all())

        def chain(direction):
            hops = [route for route in routes if route.direction == direction]
            if not hops:
                return []
            return [hops[0].source_id] + [
                route.destination_id for route in hops
            ]

        return success_response(
            "Tank device configuration fetched successfully.",
            data={
                "is_configured": bool(links),
                "requirements": requirements,
                "devices": devices,
                "uplink": chain("uplink"),
                "downlink": chain("downlink"),
            },
        )

    def post(self, request, pk):
        user = request.user
        if user.role != PARENT_USER:
            return error_response(
                "You do not have permission to configure tank devices.",
                status=status.HTTP_403_FORBIDDEN,
            )

        profile = get_owner_profile(user)
        try:
            tank = Tank.objects.get(pk=pk, user_profile=profile)
        except Tank.DoesNotExist:
            return error_response(
                "Tank not found.",
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = TankDeviceConfigSerializer(
            data=request.data,
            context={"tank": tank},
        )
        if not serializer.is_valid():
            return error_response(
                "Invalid data",
                data=serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        found = data["_devices_by_id"]
        with transaction.atomic():
            Tank.objects.select_for_update().get(pk=tank.pk)
            tank.requirements.all().delete()
            tank.tank_devices.all().delete()
            tank.routes.all().delete()

            TankDeviceRequirement.objects.bulk_create([
                TankDeviceRequirement(tank=tank, device_type=device_type, count=count)
                for device_type, count in data["requirements"].items()
            ])
            TankDevice.objects.bulk_create([
                TankDevice(tank=tank, device=found[device_id])
                for device_ids in data["devices"].values()
                for device_id in device_ids
            ])

            routes = []
            for direction, device_chain in (
                ("uplink", data["uplink"]),
                ("downlink", data["downlink"]),
            ):
                for order, (source_id, destination_id) in enumerate(
                    zip(device_chain, device_chain[1:])
                ):
                    routes.append(TankRoute(
                        tank=tank,
                        direction=direction,
                        hop_order=order,
                        source=found[source_id],
                        destination=found[destination_id],
                    ))
            TankRoute.objects.bulk_create(routes)

            tank.transmitter = found[data["uplink"][0]]
            tank.save(update_fields=["transmitter"])

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=user,
            instance=tank,
            description=f"Tank {tank.name} devices configured through APK",
        )
        return success_response(
            "Tank devices configured.",
            status=status.HTTP_200_OK,
        )

    def put(self, request, pk):
        return self.post(request, pk)