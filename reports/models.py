from django.conf import settings
from django.db import models
from django.urls import reverse


class SavedReport(models.Model):
    """A report someone set up and wants to open again. It keeps the choices, not the rows, so it is always current."""

    name = models.CharField(max_length=120)
    key = models.CharField(max_length=30)
    filters = models.JSONField(default=dict, blank=True)
    shared = models.BooleanField("share with everyone who can open this report", default=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="saved_reports")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "saved report"
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="one_saved_report_per_name")]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("saved_open", args=[self.pk])
