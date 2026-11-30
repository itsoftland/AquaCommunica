import datetime
import logging

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import status

from ...permissions import CanDeleteUser
from ...services.get_usr_profile import get_user
from ...services.users import (
    promote_child_to_parent,
    promotion_candidates,
    user_list,
)
from ...models.customuser import CustomUser
from ...serializers.users import (
    AdminSetPasswordSerializer,
    ChangePasswordSerializer,
    CustomUserListSerializer,
)
from ...utlis.responses import error_response, success_response
from ...utlis.audit import record_audit
from ...models.audit import AuditLog
from ...pagination import CustomPagination


action_log = logging.getLogger('aquacommunica.action.log')


def choose_replacement_parent(request, user):
    """Resolve which child replaces a parent user being removed.

    Returns ``(child_id, error_response)``. When the parent has candidate
    children and none was chosen (``promote_child_id`` query param / body),
    ``error_response`` asks the client to pick one (HTTP 409).
    """

    candidates = promotion_candidates(user)
    if not candidates.exists():
        return None, None

    chosen = request.query_params.get("promote_child_id") or request.data.get("promote_child_id")

    if not chosen:
        return None, error_response(
            "Select which child user should become the parent user.",
            data={
                "requires_child_selection": True,
                "children": [{"id": c.id, "email": c.email} for c in candidates],
            },
            status=status.HTTP_409_CONFLICT,
        )

    if not candidates.filter(pk=chosen).exists():
        return None, error_response(
            "Selected user is not an active child user of this user admin.",
            status=status.HTTP_400_BAD_REQUEST,
        )

    return int(chosen), None


class PermanentUserDelete(APIView):

    permission_classes = [IsAuthenticated, CanDeleteUser, ]

    def delete(self, request, pk):

        try:
            user = get_user(pk)

            self.check_object_permissions(request, user)

            child_id, ask = choose_replacement_parent(request, user)
            if ask:
                return ask

            deleted_email = user.email
            deleted_role = user.role
            deleted_user_admin_id = user.user_admin_id
            user.delete()

            promoted = None
            if child_id:
                promoted = promote_child_to_parent(child_id, deleted_user_admin_id, pk)

            record_audit(
                request,
                AuditLog.Action.DELETE,
                user=request.user,
                description=f"User {deleted_email} (id={pk}) permanently deleted",
                old_values={"id": pk, "email": deleted_email, "role": deleted_role},
                new_values=(
                    {"promoted_to_parent": promoted.email} if promoted else None
                ),
            )

            action_log.info(
                f"User permanently deleted: id={pk}, email={deleted_email}, "
                f"deleted_by={request.user.id}"
            )

            return success_response(
                f"User permanently deleted successfully.",
                status=status.HTTP_200_OK,
            )

        except CustomUser.DoesNotExist:

            action_log.warning(
                f"Permanent delete failed, user not found: id={pk}, "
                f"requested_by={request.user.id}"
            )

            return error_response(
                f"User with ID = {pk} not found",
                status=status.HTTP_404_NOT_FOUND,
            )


class SoftDeleteUser(APIView):

    permission_classes = [IsAuthenticated, CanDeleteUser, ]

    def patch(self, request, pk):

        try:
            user = get_user(pk)
        except CustomUser.DoesNotExist:

            action_log.warning(
                f"Soft delete failed, user not found: id={pk}, "
                f"requested_by={request.user.id}"
            )

            return error_response(
                f"User with ID = {pk} not found",
                status=status.HTTP_404_NOT_FOUND,
            )

        self.check_object_permissions(request, user)

        child_id, ask = choose_replacement_parent(request, user)
        if ask:
            return ask

        user.is_active = False
        user.save(update_fields=["is_active"])

        if user.role == "user_admin":
            profile = user.user_profile
            profile.is_profile_active = False
            profile.save(update_fields=["is_profile_active"])

        if user.role == "dealer":
            profile = user.dealer_profile
            profile.is_profile_active = False
            profile.save(update_fields=["is_profile_active"])

        if child_id:
            promoted = promote_child_to_parent(child_id, user.user_admin_id, user.pk)
            if promoted:
                action_log.info(
                    f"Parent {user.email} deactivated; promoted {promoted.email}"
                )

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=request.user,
            instance=user,
            description=f"User {user.email} deactivated",
            old_values={"is_active": True},
            new_values={"is_active": False},
        )

        action_log.info(
            f"User deactivated: id={pk}, email={user.email}, role={user.role}, "
            f"deactivated_by={request.user.id}"
        )

        return success_response(
            "User deactivated successfully.",
            status=status.HTTP_200_OK,
        )


class RestoreUser(APIView):
    """Undo a soft delete by reactivating the user and their profile."""

    permission_classes = [IsAuthenticated, CanDeleteUser, ]

    def patch(self, request, pk):

        try:
            user = get_user(pk)
        except CustomUser.DoesNotExist:

            action_log.warning(
                f"Restore failed, user not found: id={pk}, "
                f"requested_by={request.user.id}"
            )

            return error_response(
                f"User with ID = {pk} not found",
                status=status.HTTP_404_NOT_FOUND,
            )

        self.check_object_permissions(request, user)

        if user.is_active:
            return error_response(
                "User is already active.",
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.is_active = True
        user.save(update_fields=["is_active"])

        if user.role == "user_admin":
            profile = user.user_profile
            profile.is_profile_active = True
            profile.save(update_fields=["is_profile_active"])

        if user.role == "dealer":
            profile = user.dealer_profile
            profile.is_profile_active = True
            profile.save(update_fields=["is_profile_active"])

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=request.user,
            instance=user,
            description=f"User {user.email} restored",
            old_values={"is_active": False},
            new_values={"is_active": True},
        )

        action_log.info(
            f"User restored: id={pk}, email={user.email}, role={user.role}, "
            f"restored_by={request.user.id}"
        )

        return success_response(
            "User restored successfully.",
            status=status.HTTP_200_OK,
        )


class ChangePassword(APIView):

    permission_classes = [IsAuthenticated, ]

    def post(self, request):

        serializer = ChangePasswordSerializer(
            data=request.data,
            context={"request": request}
        )

        if not serializer.is_valid():

            action_log.warning(
                f"Password change failed, validation error: "
                f"user_id={request.user.id}, errors={list(serializer.errors.keys())}"
            )

            serializer.is_valid(raise_exception=True)

        serializer.save()

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=request.user,
            instance=request.user,
            description=f"User {request.user.email} changed password",
        )

        action_log.info(
            f"Password changed: user_id={request.user.id}, "
            f"email={request.user.email}"
        )

        return success_response(
            message="Password changed sucessfully",
            status=status.HTTP_200_OK,
        )


class AdminChangeUserPassword(APIView):
    """Change another user's password without needing their current one."""

    permission_classes = [IsAuthenticated, CanDeleteUser, ]

    def post(self, request, pk):

        try:
            user = get_user(pk)
        except CustomUser.DoesNotExist:

            action_log.warning(
                f"Admin password change failed, user not found: id={pk}, "
                f"requested_by={request.user.id}"
            )

            return error_response(
                f"User with ID = {pk} not found",
                status=status.HTTP_404_NOT_FOUND,
            )

        self.check_object_permissions(request, user)

        serializer = AdminSetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=request.user,
            instance=user,
            description=f"Password for {user.email} changed by admin",
        )

        action_log.info(
            f"Admin changed user password: id={pk}, email={user.email}, "
            f"changed_by={request.user.id}"
        )

        return success_response(
            message="Password changed successfully",
            status=status.HTTP_200_OK,
        )


class ListUsers(APIView):

    permission_classes = [IsAuthenticated, ]

    def get(self, request):

        user = request.user

        users_list = user_list(user).select_related('dealer', 'created_by', 'user_profile')

        params = request.query_params

        role = params.get("role")
        if role:
            users_list = users_list.filter(role=role)

        verified = params.get("is_verified")
        if verified in ("true", "false"):
            users_list = users_list.filter(is_verified=(verified == "true"))

        active = params.get("is_active")
        if active in ("true", "false"):
            users_list = users_list.filter(is_active=(active == "true"))

        created_at = params.get("created_at")
        if created_at:
            try:
                users_list = users_list.filter(
                    created_at__date=datetime.date.fromisoformat(created_at)
                )
            except ValueError:
                pass

        paginator = CustomPagination()

        paginated_users = paginator.paginate_queryset(
            users_list,
            request,
            view=self
        )

        serializer = CustomUserListSerializer(
            paginated_users,
            many=True
        )

        action_log.info(
            f"Users listed: requested_by={user.id}, "
            f"count={len(paginated_users)}, "
            f"page={request.query_params.get('page', 1)}"
        )

        return success_response(
            message="Users fetched successfully",
            data={
                "count": paginator.page.paginator.count,
                "next": paginator.get_next_link(),
                "previous": paginator.get_previous_link(),
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )


