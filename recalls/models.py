from django.conf import settings
from django.db import models
from django.urls import reverse

from catalog.models import Location
from core.models import CodedModel
from stock.models import QuantityField, SupplierBatch

USER = settings.AUTH_USER_MODEL


class RecallCase(CodedModel):
    class Status(models.TextChoices):
        SUSPECTED = "suspected", "Suspected"
        ATTENTION = "attention", "Pending attention"
        CONFIRMED = "confirmed", "Recall confirmed"
        RELEASED = "released", "Released"
        REVERSED = "reversed", "Reversed"

    UNDECIDED = [Status.SUSPECTED, Status.ATTENTION]
    ACTIVE = [*UNDECIDED, Status.CONFIRMED]
    CODE_PREFIX = "RCL"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="cases")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+", verbose_name="location of occurrence")
    reason = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUSPECTED, db_index=True)
    raised_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    raised_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "recall case"
        ordering = ["-id"]

    def __str__(self):
        return self.code or "recall case"

    def get_absolute_url(self):
        return reverse("recall_detail", args=[self.pk])

    @property
    def failed_holds(self):
        return [h for h in self.holds.all() if not h.applied]


class RecallHold(models.Model):
    """Whether the hold took effect at each location holding the batch (FR-066, FR-070)."""

    case = models.ForeignKey(RecallCase, on_delete=models.PROTECT, related_name="holds")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()
    applied = models.BooleanField(default=False)
    problem = models.CharField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["case", "location"], name="one_hold_per_case_location")]


class RecallDecision(models.Model):
    class Action(models.TextChoices):
        CONFIRM = "confirm", "Confirm recall"
        RELEASE = "release", "Release batch"
        REVERSE = "reverse", "Reverse recall"

    case = models.ForeignKey(RecallCase, on_delete=models.PROTECT, related_name="decisions")
    action = models.CharField(max_length=10, choices=Action.choices)
    reason = models.TextField()
    evidence = models.TextField(blank=True)
    decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Archivable(models.Model):
    """Deleting hides the record but keeps it for administrators and auditors (NFR-S5)."""

    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    archive_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        abstract = True


class InvestigationNote(Archivable):
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="notes")
    text = models.TextField()
    written_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    written_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "investigation note"
        ordering = ["id"]

    def __str__(self):
        return f"Note on {self.batch}"

    def get_absolute_url(self):
        return reverse("batch_trace", args=[self.batch_id]) + "#notes"


class RecallReport(CodedModel, Archivable):
    CODE_PREFIX = "RPT"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="reports")
    criteria = models.JSONField(default=dict)
    content = models.JSONField(help_text="The report exactly as it was generated")
    missing = models.JSONField(default=list)
    generated_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    generated_at = models.DateTimeField()
    confirmed_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "recall report"
        ordering = ["-id"]

    def __str__(self):
        return self.code or "recall report"

    def get_absolute_url(self):
        return reverse("report_detail", args=[self.pk])

    @property
    def status_label(self):
        return "Confirmed report" if self.confirmed_at else "Draft"

    @property
    def completeness(self):
        return "Incomplete" if self.missing else "Complete"
