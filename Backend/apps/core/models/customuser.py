import uuid

from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError


from apps.core.managers import CustomUserManager


class CustomUser(AbstractUser):

    class Role(models.TextChoices):
        SUPERADMIN       = "superadmin", "Super Admin"
        EXECUTIVE        = "executive", "Executive"
        DEALER           = "dealer", "Dealer"
        DEALER_EXECUTIVE = "dealer_executive", "Dealer Executive"
        PRODUCTION       = "production", "Production"
        PARENT_USER      = "parent_user", "Parent User"
        CHILD_USER       = "child_user", "Child User"
        TECHNICIAN       = "technician", "Technician"


    # A user admin may own at most this many parent users.
    MAX_PARENT_USERS_PER_ADMIN = 1

    username = None

    email = models.EmailField(
        unique=True,
        max_length=255,
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CHILD_USER,
        db_index=True,
    )

    dealer = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_users',
        limit_choices_to={"role": "dealer"},
    )

    parent_profile = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="managed_users",
        limit_choices_to={"role": "parent_user"},
    )

    state = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    district = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    created_by = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_users",
    )

    # is_active = models.BooleanField(default=True)

    is_verified = models.BooleanField(default=False)

    # Identifies the single active login session; embedded in every JWT.
    session_id = models.CharField(max_length=64, null=True, blank=True, editable=False)

    apk_login_otp = models.CharField(
        max_length=4,
        null=True,
        blank=True,
        editable=False,
    )
    apk_login_otp_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
    )
    apk_login_uid = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        editable=False,
    )
    apk_login_force = models.BooleanField(default=False, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)


    objects = CustomUserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    
    class Meta:
        db_table = "customuser"
        verbose_name = "CustomUser"
        verbose_name_plural = "CustomUsers"
        ordering = ["-created_at"]

        indexes = [
            models.Index(
                fields=["role", "is_active"],
                name="user_role_active_idx"
            ),
            models.Index(
                fields=["dealer", "role"],
                name="user_dealer_role_idx"
            ),
            models.Index(
                fields=["-created_at"],
                name="user_date_joined_idx"
            ),
        ]

    def clean(self):
        super().clean()

        if self.dealer and self.dealer.role != self.Role.DEALER:
            raise ValidationError({
                "dealer": "Assigned user must be a dealer."
            })

        if self.parent_profile and self.parent_profile.role != self.Role.PARENT_USER:
            raise ValidationError({
                "parent_user": "parent_user must have the parent_user role."
            })

        if self.parent_profile and self.parent_profile_id == self.pk:
            raise ValidationError({
                "parent_user": "A user cannot be their own parent_user."
            })

        if self.dealer and self.dealer_id == self.pk:
            raise ValidationError({
                "dealer": "A user cannot be their own dealer."
            })


    def start_new_session(self):
        self.session_id = uuid.uuid4().hex
        self.save(update_fields=["session_id"])
        return self.session_id

    def end_session(self):
        self.session_id = None
        self.save(update_fields=["session_id"])

    def __str__(self):
        return f"{self.email} ({self.role})"


    @property
    def is_superadmin(self):
        return self.role == self.Role.SUPERADMIN
    
    @property
    def is_executive(self):
        return self.role == self.Role.EXECUTIVE

    @property
    def is_dealer(self):
        return self.role == self.Role.DEALER

    @property
    def is_production(self):
        return self.role == self.Role.PRODUCTION

    @property
    def is_parent_user(self):
        return self.role == self.Role.PARENT_USER

    @property
    def is_child_user(self):
        return self.role == self.Role.CHILD_USER

    @property
    def is_techincian(self):
        return self.role == self.Role.TECHNICIAN
