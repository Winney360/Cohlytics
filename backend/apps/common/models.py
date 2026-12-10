"""
Shared base models for Cohlytics.

DB learning notes:
- An abstract model (Meta.abstract = True) does NOT create a database table.
  It only provides reusable fields/methods that child models inherit.
- Every tenant-owned table will inherit OrganizationOwnedModel so we always have:
    1) an `organization` foreign key (the tenant boundary)
    2) created_at / updated_at timestamps
- This makes tenant isolation consistent and auditable.
"""

from django.db import models


class TimeStampedModel(models.Model):
    """Adds created_at/updated_at to any model that inherits it."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class OrganizationOwnedModel(TimeStampedModel):
    """
    Base for any row that belongs to one organization (tenant).

    We use PROTECT? No - CASCADE is chosen here so deleting an org removes its
    data in dev/demo flows; in production you would usually soft-delete/archive.
    The key point is: the FK makes the tenant relationship explicit in the DB.
    """

    organization = models.ForeignKey(
        "orgs.Organization",
        on_delete=models.CASCADE,
        related_name="%(class)ss",  # e.g. Organization.programs, Organization.cohorts
    )

    class Meta:
        abstract = True
