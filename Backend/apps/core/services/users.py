import logging

from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from ..models.customuser import CustomUser
from ..models.profiles import UserProfile


action_log = logging.getLogger('aquacommunica.action.log')


def user_list(user):

    executive  = CustomUser.Role.EXECUTIVE
    dealer     = CustomUser.Role.DEALER
    production = CustomUser.Role.PRODUCTION
    parent     = CustomUser.Role.PARENT_USER
    child      = CustomUser.Role.CHILD_USER
    technician = CustomUser.Role.TECHNICIAN

    if user.is_superadmin:

        action_log.info(f"Listing users as superadmin: requested_by={user.id}")

        return CustomUser.objects.filter(
            Q(
                role__in=[
                    executive,
                    dealer,
                    production,
                    parent,
                    technician,
                ],
                created_by=user,
            )
            | Q(role=parent, created_by__role=executive)
            | Q(
                role=parent,
                user_profile__client_type=UserProfile.ClientType.DIRECT,
            )
        )

    if user.role == executive:

        action_log.info(
            f"Listing parent users by district: requested_by={user.id}, district={user.district}"
        )

        return CustomUser.objects.filter(
            role=parent,
            user_profile__district=user.district or "",
        )

    if user.role == dealer:

        action_log.info(
            f"Listing dealer users and their parent users: "
            f"requested_by={user.id}, role={user.role}"
        )

        return CustomUser.objects.filter(
            Q(
                role__in=[parent, CustomUser.Role.DEALER_EXECUTIVE],
                created_by=user,
            )
            | Q(
                role=parent,
                created_by__role=CustomUser.Role.DEALER_EXECUTIVE,
                created_by__created_by=user,
            )
        )

    if user.role == CustomUser.Role.DEALER_EXECUTIVE:

        action_log.info(
            f"Listing dealer executive parent users: requested_by={user.id}, "
            f"dealer_id={user.dealer_id}, district={user.district}"
        )

        if not user.dealer_id:
            return CustomUser.objects.none()

        return CustomUser.objects.filter(
            role=parent,
            user_profile__dealer_id=user.dealer_id,
            user_profile__district=user.district or "",
        )

    if user.is_parent_user:

        action_log.info(f"Listing child users: requested_by={user.id}")

        return CustomUser.objects.filter(
            role=child,
            parent_profile=user,
        )

    action_log.warning(
        f"User list denied: requested_by={user.id}, role={user.role}"
    )

    raise PermissionDenied("You do not have permission to list user.")







def promotion_candidates(parent):
    """Return child users directly assigned to a parent user."""
    if parent.role != CustomUser.Role.PARENT_USER:
        return CustomUser.objects.none()

    return CustomUser.objects.filter(
        parent_profile=parent,
        role=CustomUser.Role.CHILD_USER,
    ).order_by("created_at", "id")


def promote_child_to_parent(child_id, parent_id, demote_parent=False):
    """Promote a selected child and transfer the parent's profile to them."""

    with transaction.atomic():
        parent = (
            CustomUser.objects.select_for_update()
            .filter(pk=parent_id, role=CustomUser.Role.PARENT_USER)
            .first()
        )
        if parent is None:
            action_log.warning(
                f"Promotion skipped, parent not found: parent_id={parent_id}"
            )
            return None

        child = (
            CustomUser.objects.select_for_update()
            .filter(
                pk=child_id,
                parent_profile=parent,
                role=CustomUser.Role.CHILD_USER,
            )
            .first()
        )

        if child is None:
            action_log.warning(
                f"Promotion skipped, invalid child: child_id={child_id}, "
                f"parent_id={parent_id}"
            )
            return None

        profile = UserProfile.objects.select_for_update().get(user=parent)

        child.role = CustomUser.Role.PARENT_USER
        child.parent_profile = None
        child.created_by = parent.created_by
        child.dealer = parent.dealer
        child.save(update_fields=["role", "parent_profile", "created_by", "dealer"])

        CustomUser.objects.filter(
            parent_profile=parent,
            role=CustomUser.Role.CHILD_USER,
        ).exclude(pk=child.pk).update(parent_profile=child)

        if demote_parent:
            parent.role = CustomUser.Role.CHILD_USER
            parent.parent_profile = child
            parent.save(update_fields=["role", "parent_profile"])

        profile.user = child
        profile.save(update_fields=["user"])

    action_log.info(
        f"Child promoted to parent: user_id={child.id}, email={child.email}, "
        f"parent_id={parent_id}"
    )
    return child
