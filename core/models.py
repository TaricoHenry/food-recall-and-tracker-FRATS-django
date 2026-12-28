from django.conf import settings
from django.db import models


class AuditEntry(models.Model):
    """Append-only history. Database triggers also refuse UPDATE and DELETE (see core/triggers.py)."""

    at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=40, db_index=True)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.BigIntegerField(null=True)
    object_label = models.CharField(max_length=200, blank=True)
    location = models.ForeignKey("catalog.Location", null=True, on_delete=models.PROTECT, related_name="+")
    changes = models.JSONField(default=dict)
    detail = models.TextField(blank=True)
    ip = models.GenericIPAddressField(null=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("History can't be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("History can't be deleted.")

    @property
    def action_label(self):
        return self.action.replace("_", " ").capitalize()


class SubmittedRequest(models.Model):
    """One row per submitted form, so a double click or a resend is only applied once (FR-040)."""

    token = models.UUIDField(unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=60)
    result_url = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(auto_now_add=True)


class CodedModel(models.Model):
    """Gives each record a stable, readable identifier such as BATCH-012 that never changes."""

    CODE_PREFIX = ""
    CODE_DIGITS = 3
    code = models.CharField("identifier", max_length=20, unique=True, null=True, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.code:
            self.code = f"{self.CODE_PREFIX}-{self.pk:0{self.CODE_DIGITS}d}"
            type(self).objects.filter(pk=self.pk).update(code=self.code)
