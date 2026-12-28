"""The day-to-day reports. Each one returns (columns, rows); the same rows feed the screen, CSV and Excel."""

from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from catalog.models import Customer, Product, Supplier
from core.models import AuditEntry
from orders.models import DispatchAllocation, OrderLine
from orders.services import needing_reallocation
from recalls.models import RecallCase
from stock.models import BatchReceipt, StockAdjustment, StockBalance, StockMovement, StockRestriction, StockTransfer


def between(rows, field, f, is_date=False):
    suffix = "" if is_date else "__date"
    if f["start"]:
        rows = rows.filter(**{f"{field}{suffix}__gte": f["start"]})
    if f["end"]:
        rows = rows.filter(**{f"{field}{suffix}__lte": f["end"]})
    return rows


def yes(value):
    return "Yes" if value else "No"


def local(value):
    return timezone.localtime(value).replace(tzinfo=None, microsecond=0) if value else ""


def stock_on_hand(f):
    rows = StockBalance.objects.filter(on_hand__gt=0).select_related("batch__product", "batch__supplier", "location")
    rows = rows.prefetch_related("batch__restrictions").order_by("location__name", "batch__product__name", "batch__expiry_date", "id")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    return (["Location", "SKU", "Product", "Supplier", "Batch", "Supplier batch code", "Expiry date", "Status", "On hand", "Reserved",
             "Withheld", "Available", "Unit"],
            ([b.location.name, b.batch.product.sku, b.batch.product.name, b.batch.supplier.name, b.batch.code, b.batch.supplier_code,
              b.batch.expiry_date or "", b.status_label, b.on_hand, b.reserved, b.withheld, b.available, b.batch.product.unit]
             for b in rows))


def expiring(f):
    days = f["days"] or 30
    limit = timezone.localdate() + timedelta(days=days)
    rows = StockBalance.objects.filter(on_hand__gt=0, batch__expiry_date__lte=limit).select_related("batch__product", "location")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    today = timezone.localdate()
    return (["Expiry date", "Days left", "Location", "SKU", "Product", "Batch", "Supplier batch code", "Status", "On hand", "Unit"],
            ([b.batch.expiry_date, (b.batch.expiry_date - today).days, b.location.name, b.batch.product.sku, b.batch.product.name,
              b.batch.code, b.batch.supplier_code, b.batch.status_label, b.on_hand, b.batch.product.unit]
             for b in rows.order_by("batch__expiry_date", "id")))


def movements(f):
    rows = between(StockMovement.objects.all(), "at", f).select_related("batch__product", "origin", "destination", "user")
    if f["location"]:
        rows = rows.filter(origin=f["location"]) | rows.filter(destination=f["location"])
    return (["Date and time", "Type", "Batch", "Supplier batch code", "Product", "Quantity", "Unit", "From", "To", "User", "Reference", "Reason"],
            ([local(m.at), m.get_type_display(), m.batch.code, m.batch.supplier_code, m.batch.product.name, m.quantity,
              m.batch.product.unit, str(m.origin or ""), str(m.destination or ""), str(m.user), m.reference, m.reason]
             for m in rows.order_by("at", "id")))


def receipts(f):
    rows = between(BatchReceipt.objects.all(), "received_on", f, True).select_related(
        "batch__product", "batch__supplier", "location", "recorded_by")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    return (["Received", "Receipt", "Delivery reference", "Supplier", "Product", "Batch", "Supplier batch code", "Location", "Expected",
             "Received quantity", "Difference", "Unit", "Recorded by"],
            ([r.received_on, r.code, r.delivery_reference, r.batch.supplier.name, r.batch.product.name, r.batch.code,
              r.batch.supplier_code, r.location.name, r.expected_quantity if r.expected_quantity is not None else "", r.quantity,
              r.difference if r.difference is not None else "", r.unit, str(r.recorded_by)] for r in rows))


def orders(f):
    rows = between(OrderLine.objects.all(), "order__requested_date", f, True).select_related(
        "order__customer", "order__location", "product")
    if f["location"]:
        rows = rows.filter(order__location=f["location"])
    flagged = set(needing_reallocation().values_list("pk", flat=True))
    return (["Order", "Customer", "Warehouse", "Requested delivery", "Status", "Product", "Ordered", "Reserved", "Dispatched", "Outstanding",
             "Unallocated", "Unit", "Needs reallocation"],
            ([x.order.code, x.order.customer.name, x.order.location.name, x.order.requested_date, x.order.get_status_display(),
              x.product.name, x.quantity, x.reserved, x.dispatched, x.outstanding if x.order.is_open else 0, x.unallocated,
              x.product.unit, "Yes" if x.order_id in flagged else ""] for x in rows.order_by("order_id", "id")))


def dispatches(f):
    rows = between(DispatchAllocation.objects.all(), "dispatch__dispatched_at", f).select_related(
        "dispatch__order__customer", "dispatch__dispatched_by", "batch__product", "location")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    return (["Dispatched", "Dispatch", "Order", "Customer", "Product", "Batch", "Supplier batch code", "From", "Quantity", "Unit", "Recorded by"],
            ([local(a.dispatch.dispatched_at), a.dispatch.code, a.dispatch.order.code, a.dispatch.order.customer.name,
              a.batch.product.name, a.batch.code, a.batch.supplier_code, a.location.name, a.quantity, a.batch.product.unit,
              str(a.dispatch.dispatched_by)] for a in rows.order_by("dispatch__dispatched_at", "id")))


def withheld(f):
    rows = StockRestriction.objects.filter(remaining__gt=0).select_related("batch__product", "location", "created_by")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    return (["Reference", "Kind", "Batch", "Supplier batch code", "Product", "Location", "Quantity", "Unit", "Reason", "Recorded by", "Recorded"],
            ([r.code, r.get_kind_display(), r.batch.code, r.batch.supplier_code, r.batch.product.name, r.location.name, r.remaining,
              r.batch.product.unit, r.reason, str(r.created_by), local(r.created_at)] for r in rows.order_by("id")))


def discrepancies(f):
    rows = between(StockTransfer.objects.exclude(received_at=None), "sent_at", f).select_related(
        "batch__product", "source", "destination", "resolved_by")
    rows = [t for t in rows.order_by("id") if t.received != t.quantity or t.damaged or t.resolution]
    if f["location"]:
        rows = [t for t in rows if f["location"].pk in (t.source_id, t.destination_id)]
    return (["Transfer", "Batch", "Product", "From", "To", "Sent", "Received", "Damaged", "Still in transit", "Status", "Resolution", "Reason", "Resolved by"],
            ([t.code, t.batch.code, t.batch.product.name, t.source.name, t.destination.name, t.quantity, t.received, t.damaged,
              t.in_transit, t.get_status_display(), t.resolution, t.resolution_reason, str(t.resolved_by or "")] for t in rows))


def products(f):
    rows = Product.objects.annotate(total=Sum("batches__balances__on_hand"), kinds=Count("batches", distinct=True))
    return (["SKU", "Product", "Unit", "Storage notes", "Expiry date required", "Active", "Batches", "On hand"],
            ([p.sku, p.name, p.unit, p.storage_notes, yes(p.expiry_required), yes(p.is_active), p.kinds, p.total or 0]
             for p in rows.order_by("sku")))


def suppliers(f):
    rows = Supplier.objects.annotate(n=Count("batches", distinct=True), last=Max("batches__receipts__received_on"))
    return (["Supplier", "Name", "Contact", "Phone", "Email", "Active", "Batches", "Last delivery"],
            ([s.code, s.name, s.contact_name, s.phone, s.email, yes(s.is_active), s.n, s.last or ""] for s in rows.order_by("name")))


def customers(f):
    rows = Customer.objects.annotate(n=Count("orders", distinct=True), last=Max("orders__requested_date")).order_by("name")
    contact = f["user"].can("customers.contact")
    columns = ["Customer", "Name", "Active", "Orders", "Latest delivery date"]
    if contact:
        columns += ["Contact", "Phone", "Email", "Delivery address"]
    return columns, ([c.code, c.name, yes(c.is_active), c.n, c.last or "",
                      *([c.contact_name, c.phone, c.email, c.delivery_address] if contact else [])] for c in rows)


def adjustments(f):
    rows = between(StockAdjustment.objects.all(), "requested_at", f).select_related("batch__product", "location", "requested_by", "decided_by")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    return (["Adjustment", "Requested", "Batch", "Product", "Location", "Change", "Unit", "Reason", "Requested by", "Status", "Decided by", "Decided"],
            ([a.code, local(a.requested_at), a.batch.code, a.batch.product.name, a.location.name, a.change, a.batch.product.unit, a.reason,
              str(a.requested_by), a.get_status_display(), str(a.decided_by or ""), local(a.decided_at)] for a in rows.order_by("id")))


def recalls(f):
    rows = between(RecallCase.objects.all(), "raised_at", f).select_related("batch__product", "batch__supplier", "location", "raised_by")
    if f["location"]:
        rows = rows.filter(location=f["location"])
    rows = rows.prefetch_related("decisions__decided_by").order_by("id")
    return (["Case", "Raised", "Batch", "Supplier batch code", "Product", "Supplier", "Found at", "Reason", "Raised by", "Status", "Decisions"],
            ([c.code, local(c.raised_at), c.batch.code, c.batch.supplier_code, c.batch.product.name, c.batch.supplier.name, c.location.name,
              c.reason, str(c.raised_by), c.get_status_display(),
              "; ".join(f"{d.get_action_display()} by {d.decided_by}: {d.reason}" for d in c.decisions.all())] for c in rows))


def changes(f):
    """The system history, limited to the reader's own locations and without contact details they may not see."""
    rows = between(AuditEntry.objects.select_related("location"), "at", f)
    if f["location"]:
        rows = rows.filter(location=f["location"])
    if own := f["user"].location_ids:
        rows = rows.filter(Q(location__in=own) | Q(location=None))
    contact = f["user"].can("customers.contact")

    def text(a):
        if a.object_type == "customer" and not contact:
            return "Customer details changed"
        return "; ".join(f"{k}: {' to '.join(str(x or 'empty') for x in v) if isinstance(v, list) and len(v) == 2 else v}"
                         for k, v in a.changes.items())

    return (["Date and time", "User", "Action", "Record", "Location", "What changed", "Detail"],
            ([local(a.at), a.username, a.action_label, a.object_label, str(a.location or ""), text(a), a.detail]
             for a in rows.order_by("id").iterator(2000)))


def denied(f):
    rows = between(AuditEntry.objects.filter(action__in=["access_denied", "login_failed", "login_blocked", "account_locked", "dispatch_refused"]),
                   "at", f)
    return (["Date and time", "User", "What happened", "Detail", "Address"],
            ([local(a.at), a.username, a.action_label, a.detail, a.ip or ""] for a in rows.order_by("id")))


REPORTS = {
    "stock": ("Stock on hand", "Every batch at every location, with what can be sent", stock_on_hand, {"location"}, "reports.view"),
    "expiring": ("Expiring stock", "Stock past or close to its expiry date", expiring, {"location", "days"}, "reports.view"),
    "movements": ("Stock movements", "The full stock ledger", movements, {"location", "dates"}, "reports.view"),
    "receipts": ("Receipts", "Deliveries, with expected and received quantities", receipts, {"location", "dates"}, "reports.view"),
    "orders": ("Orders", "Ordered, reserved, dispatched and outstanding quantities", orders, {"location", "dates"}, "reports.view"),
    "dispatches": ("Dispatches", "Which batch went to which customer", dispatches, {"location", "dates"}, "reports.view"),
    "withheld": ("Withheld stock", "Quarantined, damaged and returned stock", withheld, {"location"}, "reports.view"),
    "discrepancies": ("Transfer discrepancies", "Short or damaged transfers and how they were settled", discrepancies, {"location", "dates"}, "reports.view"),
    "adjustments": ("Stock adjustments", "Requested corrections, and who approved them", adjustments, {"location", "dates"}, "reports.view"),
    "recalls": ("Recall cases", "Suspected issues, recalls and the decisions made", recalls, {"location", "dates"}, "reports.view"),
    "products": ("Products", "Every product and how much of it is in stock", products, set(), "reports.view"),
    "suppliers": ("Suppliers", "Every supplier and their latest delivery", suppliers, set(), "reports.view"),
    "customers": ("Customers", "Every customer and their orders", customers, set(), "reports.view"),
    "history": ("System history", "Who changed what, and when", changes, {"location", "dates"}, "audit.view"),
    "denied": ("Refused requests", "Refused actions, failed logins and blocked dispatches", denied, {"dates"}, "audit.view"),
}
