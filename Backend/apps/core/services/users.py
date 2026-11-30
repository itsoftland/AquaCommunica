import logging

from django.db import transaction
from rest_framework.exceptions import PermissionDenied

from ..models.customuser import CustomUser


action_log = logging.getLogger('aquacommunica.action.log')


def user_list(user):

    executive  = CustomUser.Role.EXECUTIVE
    dealer     = CustomUser.Role.DEALER
    user_admin = CustomUser.Role.USER_ADMIN
    production = CustomUser.Role.PRODUCTION
    parent     = CustomUser.Role.PARENT_USER
    child      = CustomUser.Role.CHILD_USER

    if user.is_superadmin:

        action_log.info(f"Listing users as superadmin: requested_by={user.id}")

        user_list = CustomUser.objects.filter(
            role__in=[
                executive,
                dealer,
                user_admin,
                production,
            ],
            created_by=user,
        )

        return user_list

    if user.role in [
        executive,
        dealer,
    ]:

        action_log.info(
            f"Listing user admins: requested_by={user.id}, role={user.role}"
        )

        user_list = CustomUser.objects.filter(
            role=user_admin,
            created_by=user,
        )

        return user_list

    if user.is_user_admin:

        action_log.info(f"Listing parent/child users: requested_by={user.id}")

        user_list = CustomUser.objects.filter(
            role__in=[
                parent,
                child,
            ],
            created_by=user
        )

        return user_list

    action_log.warning(
        f"User list denied: requested_by={user.id}, role={user.role}"
    )

    raise PermissionDenied("You do not have permission to list user.")







def promotion_candidates(parent):
    """Active child users who could replace ``parent`` (a parent user being removed).

    Empty when ``parent`` isn't a parent user, or the user admin still has
    another active parent.
    """

    if parent.role != CustomUser.Role.PARENT_USER or not parent.user_admin_id:
        return CustomUser.objects.none()

    other_active_parent = CustomUser.objects.filter(
        user_admin_id=parent.user_admin_id,
        role=CustomUser.Role.PARENT_USER,
        is_active=True,
    ).exclude(pk=parent.pk).exists()

    if other_active_parent:
        return CustomUser.objects.none()

    return CustomUser.objects.filter(
        user_admin_id=parent.user_admin_id,
        role=CustomUser.Role.CHILD_USER,
        is_active=True,
    ).order_by("created_at", "id")


def promote_child_to_parent(child_id, user_admin_id, removed_user_id=None):
    """Make the chosen child user the parent user of ``user_admin_id``.

    Returns the promoted user, or None if the child is not an active child of
    that user admin.
    """

    with transaction.atomic():
        child = (
            CustomUser.objects.select_for_update()
            .filter(
                pk=child_id,
                user_admin_id=user_admin_id,
                role=CustomUser.Role.CHILD_USER,
                is_active=True,
            )
            .first()
        )

        if child is None:
            action_log.warning(
                f"Promotion skipped, invalid child: child_id={child_id}, "
                f"user_admin={user_admin_id}"
            )
            return None

        child.role = CustomUser.Role.PARENT_USER
        child.save(update_fields=["role"])

    action_log.info(
        f"Child promoted to parent: user_id={child.id}, email={child.email}, "
        f"user_admin={user_admin_id}, replaced_parent={removed_user_id}"
    )
    return child
