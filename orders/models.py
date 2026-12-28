from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse

from catalog.models import Customer, Location, Product
from core.models import CodedModel
from stock.models import QuantityField, StockRestriction, SupplierBatch, positive

USER = settings.AUTH_USER_MODEL


class CustomerOrder(CodedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending"
        PARTIAL = "partial", "Partially dispatched"
        FULL = "full", "Fully dispatched"
        CANCELLED = "cancelled", "Cancelled"

    OPEN = [Status.PENDING, Status.PARTIAL]
    CODE_PREFIX = "ORD"
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="orders", verbose_name="supplying warehouse")
    requested_date = models.DateField("requested delivery date", db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "customer order"
        ordering = ["-id"]

    def __str__(self):
        return self.code or "new order"

    def get_absolute_url(self):
        return reverse("order_detail", args=[self.pk])

    @property
    def is_open(self):
        return self.status in self.OPEN


class OrderLine(models.Model):
    order = models.ForeignKey(CustomerOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="order_lines")
    quantity = QuantityField()
    dispatched = QuantityField(default=0)
    reserved = QuantityField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            positive("order_line_quantity_positive"),
            models.UniqueConstraint(fields=["order", "product"], name="one_line_per_product"),
            models.CheckConstraint(
                condition=Q(quantity__gte=F("dispatched") + F("reserved"), dispatched__gte=0, reserved__gte=0),
                name="order_line_not_over_supplied"),
        ]

    def __str__(self):
        return f"{self.order} {self.product}"

    @property
    def outstanding(self):
        return self.quantity - self.dispatched

    @property
    def unallocated(self):
        return self.outstanding - self.reserved if self.order.is_open else Decimal(0)


class StockReservation(models.Model):
    line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="reservations")
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="reservations")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField(help_text="Quantity still reserved")
    # Set when stock was taken away from the order (quarantine, stock count), so it needs reallocating.
    taken_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["line", "batch", "location"], name="one_reservation_per_line_batch_location"),
            models.CheckConstraint(condition=Q(quantity__gte=0), name="reservation_not_negative"),
        ]


class Dispatch(CodedModel):
    CODE_PREFIX = "DSP"
    order = models.ForeignKey(CustomerOrder, on_delete=models.PROTECT, related_name="dispatches")
    dispatched_at = models.DateTimeField(db_index=True)
    dispatched_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name_plural = "dispatches"

    def __str__(self):
        return self.code or "dispatch"

    def get_absolute_url(self):
        return reverse("dispatch_detail", args=[self.pk])


class DispatchAllocation(models.Model):
    """What physically left: the actual batch, location and quantity (FR-057)."""

    dispatch = models.ForeignKey(Dispatch, on_delete=models.PROTECT, related_name="allocations")
    line = models.ForeignKey(OrderLine, on_delete=models.PROTECT, related_name="allocations")
    batch = models.ForeignKey(SupplierBatch, on_delete=models.PROTECT, related_name="allocations")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()

    class Meta:
        ordering = ["id"]
        constraints = [positive("allocation_quantity_positive")]

    @property
    def returned(self):
        return sum((r.restriction.quantity for r in self.returns.all()), Decimal(0))

    @property
    def returnable(self):
        return self.quantity - self.returned


class CustomerReturn(CodedModel):
    CODE_PREFIX = "RET"
    allocation = models.ForeignKey(DispatchAllocation, on_delete=models.PROTECT, related_name="returns")
    restriction = models.OneToOneField(StockRestriction, on_delete=models.PROTECT, related_name="customer_return")
    recorded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "customer return"
        ordering = ["-id"]

    def __str__(self):
        return self.code or "return"

    def get_absolute_url(self):
        return self.restriction.get_absolute_url()
