from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as BaseUserManager
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property

from .permissions import GRANTABLE, ROLE_PERMISSIONS, Role


class UserManager(BaseUserManager):
    def create_superuser(self, username, email=None, password=None, **fields):
        """The first administrator, made from the command line."""
        return super().create_superuser(username, email, password, **{"role": Role.ADMIN, **fields})


class User(AbstractUser):
    first_name = last_name = None
    REQUIRED_FIELDS = ["full_name"]
    objects = UserManager()

    full_name = models.CharField(max_length=120)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.WAREHOUSE)
    locations = models.ManyToManyField("catalog.Location", blank=True, help_text="Leave empty for every location")
    extra_permissions = models.JSONField(default=list, blank=True)
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    must_change_password = models.BooleanField(default=False)

    class Meta:
        ordering = ["username"]

    def __str__(self):
        return f"{self.full_name} ({self.username})" if self.full_name else self.username

    def get_absolute_url(self):
        return reverse("user_detail", args=[self.pk])

    def get_full_name(self):
        return self.full_name or self.username

    def can(self, permission):
        return self.is_active and (permission in ROLE_PERMISSIONS.get(self.role, ()) or permission in GRANTABLE and permission in self.extra_permissions)

    @cached_property
    def location_ids(self):
        """Assigned locations; an empty set means every location."""
        return set(self.locations.values_list("pk", flat=True))

    def works_at(self, location):
        return not self.location_ids or location.pk in self.location_ids

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())
