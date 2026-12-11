"""
Accounts models: User and Membership.

DB learning notes:
- User is our AUTH_USER_MODEL. Django stores the password hash, last_login,
  is_active, etc. We extend AbstractUser so we keep that built-in behavior.
- Membership is the table that answers: "which user belongs to which
  organization, and with what role?"
  This is a many-to-many relationship WITH extra data (role, is_default).
  That's why we model it as an explicit table instead of a plain ManyToManyField.
- unique constraint (user, organization) means the same person cannot be added
  twice to the same org, but CAN belong to multiple different orgs.
"""

from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.db import models
from django.utils import timezone
from datetime import timedelta
import hashlib
import secrets

from apps.common.models import TimeStampedModel


class User(AbstractUser):
    """Platform user. A person can hold memberships in multiple organizations."""

    email = models.EmailField(unique=True)
    # We use email as the login identifier.
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]  # required by createsuperuser

    def __str__(self) -> str:
        return self.email or self.username


class Membership(TimeStampedModel):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        TRAINER = "trainer", "Trainer"
        LEARNER = "learner", "Learner"

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    organization = models.ForeignKey(
        "orgs.Organization",
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    is_active = models.BooleanField(default=True)
    # When a user belongs to multiple orgs, one can be the default/active context.
    is_default = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "organization"],
                name="uniq_membership_user_organization",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "role"], name="idx_membership_org_role"),
            models.Index(fields=["user", "is_default"], name="idx_membership_user_default"),
        ]

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization} ({self.role})"


class Invitation(TimeStampedModel):
    """Single-use, expiring invitation for a trainer or learner account."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"

    organization = models.ForeignKey("orgs.Organization", on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField()
    role = models.CharField(max_length=20, choices=Membership.Role.choices)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    program = models.ForeignKey("cohorts.Program", on_delete=models.SET_NULL, null=True, blank=True, related_name="invitations")
    cohort = models.ForeignKey("cohorts.Cohort", on_delete=models.SET_NULL, null=True, blank=True, related_name="invitations")
    group = models.ForeignKey("cohorts.Group", on_delete=models.SET_NULL, null=True, blank=True, related_name="invitations")
    token_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sent_invitations")
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=("organization", "email", "status"), name="idx_invite_org_email_status")]

    @staticmethod
    def issue_token():
        token = secrets.token_urlsafe(32)
        return token, hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def digest_token(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @property
    def is_valid(self):
        return self.status == self.Status.PENDING and self.expires_at > timezone.now()

    @classmethod
    def default_expiry(cls):
        return timezone.now() + timedelta(days=7)
