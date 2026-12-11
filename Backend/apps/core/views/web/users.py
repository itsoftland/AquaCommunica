import datetime
import logging

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.db import transaction

from ...permissions import CanDeleteUser, CanSetUserPassword
from ...services.get_usr_profile import get_user
from ...services.users import (
    promote_child_to_parent,
    promotion_candidates,
    user_list,
)
from ...models.customuser import CustomUser
from ...models.profiles import UserProfile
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
            "Selected user is not a child of this parent user.",
            status=status.HTTP_400_BAD_REQUEST,
        )

    return int(chosen), None


class PermanentUserDelete(APIView):

    permission_classes = [IsAuthenticated, CanDeleteUser, ]

    def delete(self, request, pk):

        try:
            with transaction.atomic():
                user = CustomUser.objects.select_for_update().get(pk=pk)

                self.check_object_permissions(request, user)

                child_id, ask = choose_replacement_parent(request, user)
                if ask:
                    return ask

                promoted = None
                if child_id:
                    promoted = promote_child_to_parent(child_id, user.pk)
                    if promoted is None:
                        return error_response(
                            "The selected child is no longer available. Refresh and try again.",
                            status=status.HTTP_409_CONFLICT,
                        )

                deleted_email = user.email
                deleted_role = user.role
                user.delete()

                record_audit(
                    request,
                    AuditLog.Action.DELETE,
                    user=request.user,
                    description=f"User {deleted_email} (id={pk}) permanently deleted",
                    old_values={"id": pk, "email": deleted_email, "role": deleted_role},
                    new_values=(
                        {
                            "promoted_to_parent": {
                                "id": promoted.id,
                                "email": promoted.email,
                            }
                        }
                        if promoted
                        else None
                    ),
                )

            action_log.info(
                f"User permanently deleted: id={pk}, email={deleted_email}, "
                f"deleted_by={request.user.id}"
            )

            return success_response(
                "User permanently deleted successfully.",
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
        except UserProfile.DoesNotExist:
            action_log.exception(
                "Permanent delete failed, parent user profile missing: id=%s",
                pk,
            )
            return error_response(
                "Parent user profile could not be transferred. The user was not deleted.",
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class PromoteChildUser(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        parent = request.user
        if parent.role != CustomUser.Role.PARENT_USER:
            return error_response(
                "Only a parent user can promote one of their child users.",
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            promoted = promote_child_to_parent(
                pk,
                parent.pk,
                demote_parent=True,
            )
        except UserProfile.DoesNotExist:
            action_log.exception(
                "Child promotion failed, parent user profile missing: id=%s",
                parent.pk,
            )
            return error_response(
                "Parent user profile could not be transferred. No roles were changed.",
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if promoted is None:
            return error_response(
                "The selected user is not one of your child users.",
                status=status.HTTP_400_BAD_REQUEST,
            )

        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=parent,
            instance=promoted,
            description=f"Child user {promoted.email} promoted to parent user",
            old_values={
                "role": CustomUser.Role.CHILD_USER,
                "parent_profile": parent.pk,
            },
            new_values={
                "role": CustomUser.Role.PARENT_USER,
                "parent_profile": None,
            },
        )
        record_audit(
            request,
            AuditLog.Action.UPDATE,
            user=parent,
            instance=parent,
            description=f"Parent user {parent.email} demoted to child user",
            old_values={
                "role": CustomUser.Role.PARENT_USER,
                "parent_profile": None,
            },
            new_values={
                "role": CustomUser.Role.CHILD_USER,
                "parent_profile": promoted.pk,
            },
        )

        return success_response(
            "Child user promoted successfully. Your account is now a child user.",
            data={
                "promoted_user_id": promoted.pk,
                "demoted_user_id": parent.pk,
                "parent_profile": promoted.pk,
                "current_user_role": CustomUser.Role.CHILD_USER,
            },
            status=status.HTTP_200_OK,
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

        user.is_active = False
        user.save(update_fields=["is_active"])

        if user.role == CustomUser.Role.PARENT_USER:
            profile = getattr(user, "user_profile", None)
            if profile:
                profile.is_profile_active = False
                profile.save(update_fields=["is_profile_active"])

        if user.role == "dealer":
            profile = user.dealer_profile
            profile.is_profile_active = False
            profile.save(update_fields=["is_profile_active"])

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

        if user.role == CustomUser.Role.PARENT_USER:
            profile = getattr(user, "user_profile", None)
            if profile:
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

    permission_classes = [IsAuthenticated, CanSetUserPassword, ]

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


