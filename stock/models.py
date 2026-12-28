from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from catalog.models import Location, Product, Supplier
from core.models import CodedModel

USER = settings.AUTH_USER_MODEL


def now():
    return timezone.now()


class QuantityField(models.DecimalField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_digits", 14)
        kwargs.setdefault("decimal_places", 3)
        super().__init__(*args, **kwargs)


def positive(name):
    return models.CheckConstraint(condition=Q(quantity__gt=0), name=name)


class SupplierBatch(CodedModel):
    """One supplier batch: supplier + product + the supplier's printed code (FR-011)."""

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        ON_HOLD = "on_hold", "On hold"
        RECALLED = "recalled", "Recalled"

    CODE_PREFIX = "BATCH"
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="batches")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batches")
    supplier_code = models.CharField("supplier batch code", max_length=80, db_index=True)
    expiry_date = models.DateField(null=True, blank=True)
    best_before_date = models.DateField(null=True, blank=True)
    first_received_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE, db_index=True)
    # Set when a required expiry date is missing (FR-019). Only a manager clears it.
    inspection_hold = models.BooleanField(default=False)

    IDENTITY = ("supplier_id", "product_id", "supplier_code")

    def save(self, *args, **kwargs):
        """A batch belongs to one supplier, product and code for good (FR-016)."""
        if self.pk and (old := type(self).objects.filter(pk=self.pk).values_list(*self.IDENTITY).first()):
            if old != tuple(getattr(self, f) for f in self.IDENTITY):
                raise PermissionError("A batch can't move to another supplier, product or batch code.")
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "supplier batch"
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["supplier", "product", "supplier_code"], name="one_batch_per_supplier_product_code")
        ]

    def __str__(self):
        return f"{self.code} ({self.supplier_code})"

    def get_absolute_url(self):
        return reverse("batch_detail", args=[self.pk])

    def date_block(self, today=None):
        """Which date stops this batch being sent out, if any (FR-062)."""
        today = today or timezone.localdate()
        if self.expiry_date and self.expiry_date < today:
            return "Expired", f"passed its expiry date on {self.expiry_date:%-d %b %Y}"
        if self.best_before_date and self.best_before_date < today:
            return "Past best before", f"passed its best before date on {self.best_before_date:%-d %b %Y}"
        return None

    @property
    def status_label(self):
        if self.status == self.Status.AVAILABLE and (block := self.date_block()):
            return block[0]
        return self.get_status_display()

    @property
    def sendable(self):
        return self.status == self.Status.AVAILABLE and not self.date_block()

    def block_text(self):
        """Names the batch and why it can't be sent (NFR-S3)."""
        if self.status != self.Status.AVAILABLE:
            return f"{self} is {self.get_status_display()}, so it can't be sent to a customer."
        if block := self.date_block():
            return f"{self} {block[1]}, so it can't be sent to a customer."
        return ""


class StockBalance(models.Model):
    """Running totals per batch and location. Always equal to the sum of the movements (FR-038)."""

    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="balances")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="balances")
    on_hand = QuantityField(default=0)
    withheld = QuantityField(default=0, help_text="Quarantined, damaged or returned quantity")
    reserved = QuantityField(default=0)
    on_hold = models.BooleanField(default=False, help_text="A safety hold has been applied here")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "location"], name="one_balance_per_batch_location"),
            models.CheckConstraint(
                condition=Q(on_hand__gte=0, withheld__gte=0, reserved__gte=0), name="balance_never_negative"),
            models.CheckConstraint(
                condition=Q(on_hand__gte=F("withheld") + F("reserved")), name="balance_not_overcommitted"),
        ]

    def __str__(self):
        return f"{self.batch} at {self.location}"

    @property
    def free(self):
        """Not reserved and not withheld, whatever the batch status."""
        return self.on_hand - self.withheld - self.reserved

    @property
    def available(self):
        return self.free if self.batch.sendable and not self.on_hold else Decimal(0)

    @property
    def status_label(self):
        batch = self.batch
        if batch.status == batch.Status.RECALLED:
            return "Recalled"
        if batch.status == batch.Status.ON_HOLD or self.on_hold:
            return "On hold"
        if not self.on_hand:
            return "No stock"
        if self.withheld and self.withheld == self.on_hand:
            kinds = {r.get_kind_display() for r in self.open_restrictions}
            return kinds.pop() if len(kinds) == 1 else "Quarantined"
        if batch.date_block():
            return batch.date_block()[0]
        return "Partly withheld" if self.withheld else "Available"

    @property
    def open_restrictions(self):
        return [r for r in self.batch.restrictions.all() if r.location_id == self.location_id and r.remaining]


class BatchReceipt(CodedModel):
    CODE_PREFIX = "REC"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="receipts")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="receipts")
    quantity = QuantityField()
    unit = models.CharField(max_length=30)
    expected_quantity = QuantityField(null=True, blank=True)
    received_on = models.DateField()
    delivery_reference = models.CharField(max_length=80, db_index=True)
    recorded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "receipt"
        ordering = ["received_on", "id"]
        constraints = [positive("receipt_quantity_positive")]

    def __str__(self):
        return f"{self.code} ({self.delivery_reference})"

    def get_absolute_url(self):
        return reverse("receipt_detail", args=[self.pk])

    @property
    def difference(self):
        return None if self.expected_quantity is None else self.quantity - self.expected_quantity


class StockTransfer(CodedModel):
    class Status(models.TextChoices):
        IN_TRANSIT = "in_transit", "In transit"
        DISCREPANCY = "discrepancy", "Discrepancy"
        COMPLETED = "completed", "Completed"

    CODE_PREFIX = "TRF"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="transfers")
    source = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    destination = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()
    received = QuantityField(default=0)
    damaged = QuantityField(default=0, help_text="Part of the received quantity")
    returned = QuantityField(default=0)
    lost = QuantityField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IN_TRANSIT, db_index=True)
    held_move = models.BooleanField("authorised move of held stock", default=False)
    note = models.TextField(blank=True)
    sent_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    sent_at = models.DateTimeField(auto_now_add=True)
    received_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    received_at = models.DateTimeField(null=True)
    resolved_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    resolved_at = models.DateTimeField(null=True)
    resolution = models.CharField(max_length=20, blank=True)
    resolution_reason = models.TextField(blank=True)

    class Meta:
        verbose_name = "stock transfer"
        ordering = ["-id"]
        constraints = [
            positive("transfer_quantity_positive"),
            models.CheckConstraint(
                condition=Q(quantity__gte=F("received") + F("returned") + F("lost")), name="transfer_not_over_received"),
        ]

    def __str__(self):
        return self.code or "transfer"

    def get_absolute_url(self):
        return reverse("transfer_detail", args=[self.pk])

    @property
    def in_transit(self):
        return self.quantity - self.received - self.returned - self.lost


class StockAdjustment(CodedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting approval"
        APPLIED = "applied", "Applied"
        REJECTED = "rejected", "Rejected"

    CODE_PREFIX = "ADJ"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="adjustments")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    change = QuantityField()
    reason = models.TextField()
    corrects = models.ForeignKey("StockMovement", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(USER, null=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True)
    decision_note = models.TextField(blank=True)

    class Meta:
        verbose_name = "stock adjustment"
        ordering = ["-id"]
        constraints = [models.CheckConstraint(condition=~Q(change=0), name="adjustment_not_zero")]

    def __str__(self):
        return self.code or "adjustment"

    def get_absolute_url(self):
        return reverse("adjustment_detail", args=[self.pk])


class StockRestriction(CodedModel):
    """Part of a batch withheld at one location: quarantine, damage or a customer return (FR-032, FR-054)."""

    class Kind(models.TextChoices):
        HOLD = "hold", "On hold"
        QUARANTINE = "quarantine", "Quarantined"
        DAMAGED = "damaged", "Damaged"
        RETURNED = "returned", "Returned"

    CODE_PREFIX = "QTN"
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="restrictions")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    quantity = QuantityField()
    remaining = QuantityField()
    reason = models.TextField()
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "withheld stock"
        ordering = ["-id"]
        constraints = [
            positive("restriction_quantity_positive"),
            models.CheckConstraint(condition=Q(remaining__gte=0, remaining__lte=F("quantity")), name="restriction_remaining_valid"),
        ]

    def __str__(self):
        return self.code or "withheld stock"

    def get_absolute_url(self):
        return reverse("restriction_detail", args=[self.pk])

    @property
    def status_label(self):
        return self.get_kind_display() if self.remaining else "Closed"


class RestrictionDecision(models.Model):
    class Action(models.TextChoices):
        RELEASE = "release", "Release to available stock"
        DISPOSE = "dispose", "Dispose of"
        SUPPLIER = "supplier", "Return to supplier"

    restriction = models.ForeignKey(StockRestriction, on_delete=models.PROTECT, related_name="decisions")
    action = models.CharField(max_length=12, choices=Action.choices)
    quantity = QuantityField()
    reason = models.TextField()
    evidence = models.TextField()
    decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "withheld stock decision"
        ordering = ["id"]

    def get_absolute_url(self):
        return self.restriction.get_absolute_url()


class StockMovement(models.Model):
    """The append-only stock ledger. Written only by stock.services.post()."""

    class Type(models.TextChoices):
        RECEIPT = "receipt", "Receipt"
        TRANSFER_SENT = "transfer_sent", "Transfer sent"
        TRANSFER_RECEIVED = "transfer_received", "Transfer received"
        TRANSFER_RETURNED = "transfer_returned", "Transfer returned to source"
        TRANSFER_LOST = "transfer_lost", "Transfer written off"
        ADJUST_UP = "adjust_up", "Adjustment up"
        ADJUST_DOWN = "adjust_down", "Adjustment down"
        DISPATCH = "dispatch", "Dispatch"
        CUSTOMER_RETURN = "customer_return", "Customer return"
        WITHHOLD = "withhold", "Withheld"
        RELEASE = "release", "Released"
        DISPOSAL = "disposal", "Disposal"
        SUPPLIER_RETURN = "supplier_return", "Returned to supplier"

    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="movements")
    type = models.CharField(max_length=20, choices=Type.choices)
    quantity = QuantityField()
    origin = models.ForeignKey(Location, null=True, on_delete=models.PROTECT, related_name="movements_out")
    destination = models.ForeignKey(Location, null=True, on_delete=models.PROTECT, related_name="movements_in")
    at = models.DateTimeField(default=now, db_index=True)
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    reference = models.CharField(max_length=80, blank=True)
    reason = models.TextField(blank=True)
    receipt = models.ForeignKey(BatchReceipt, null=True, on_delete=models.PROTECT, related_name="movements")
    transfer = models.ForeignKey(StockTransfer, null=True, on_delete=models.PROTECT, related_name="movements")
    adjustment = models.ForeignKey(StockAdjustment, null=True, on_delete=models.PROTECT, related_name="movements")
    restriction = models.ForeignKey(StockRestriction, null=True, on_delete=models.PROTECT, related_name="movements")
    allocation = models.ForeignKey("orders.DispatchAllocation", null=True, on_delete=models.PROTECT, related_name="movements")

    class Meta:
        verbose_name = "stock movement"
        ordering = ["at", "id"]
        constraints = [positive("movement_quantity_positive")]

    def __str__(self):
        return f"{self.get_type_display()} {self.quantity.normalize():f}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Stock movements can't be changed. Record a correction instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Stock movements can't be deleted.")
