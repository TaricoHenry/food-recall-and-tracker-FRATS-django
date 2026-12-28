"""Follows one batch from supplier to customer. Used by the trace page and the recall report."""

from decimal import Decimal

from django.utils import timezone

from orders.models import CustomerReturn, DispatchAllocation, StockReservation
from stock.models import StockMovement
from stock.services import in_transit, reconcile


def number(value):
    return format(Decimal(value).normalize(), "f")


def when(value):
    return timezone.localtime(value).strftime("%-d %b %Y, %-I:%M %p")


def day(value):
    return value.strftime("%-d %b %Y") if value else ""


def build(batch):
    """Returns (content, missing). Content is plain JSON, so a report can store it exactly as shown."""
    receipts = list(batch.receipts.select_related("location", "recorded_by"))
    balances = list(batch.balances.select_related("batch__product", "location").prefetch_related("batch__restrictions"))
    balances.sort(key=lambda b: b.location.name)
    movements = list(batch.movements.select_related("origin", "destination", "user"))
    allocations = list(
        DispatchAllocation.objects.filter(batch=batch)
        .select_related("dispatch__order__customer", "location").order_by("dispatch__dispatched_at", "id"))
    returned = {}
    for row in CustomerReturn.objects.filter(allocation__batch=batch).select_related("restriction"):
        returned[row.allocation_id] = returned.get(row.allocation_id, 0) + row.restriction.quantity
    reservations = (
        StockReservation.objects.filter(batch=batch, quantity__gt=0)
        .select_related("line__order__customer", "location").order_by("line__order__requested_date", "id"))

    content = {
        "batch": {
            "id": batch.pk, "code": batch.code, "supplier_code": batch.supplier_code,
            "supplier": str(batch.supplier), "product": str(batch.product), "unit": batch.product.unit,
            "expiry": day(batch.expiry_date), "best_before": day(batch.best_before_date), "status": batch.status_label,
        },
        "receipts": [
            {"code": r.code, "delivery": r.delivery_reference, "received": day(r.received_on), "location": str(r.location),
             "quantity": number(r.quantity), "user": str(r.recorded_by)} for r in receipts],
        "stock": [
            {"location": str(b.location), "on_hand": number(b.on_hand), "reserved": number(b.reserved),
             "withheld": number(b.withheld), "available": number(b.available), "status": b.status_label}
            for b in balances],
        "in_transit": number(in_transit(batch)),
        "movements": [
            {"at": when(m.at), "type": m.get_type_display(), "quantity": number(m.quantity), "origin": str(m.origin or ""),
             "destination": str(m.destination or ""), "user": str(m.user), "reference": m.reference, "reason": m.reason}
            for m in movements],
        "supplied": [
            {"customer": str(a.dispatch.order.customer), "contact": a.dispatch.order.customer.contact_name,
             "phone": a.dispatch.order.customer.phone, "address": a.dispatch.order.customer.delivery_address,
             "order": a.dispatch.order.code, "order_id": a.dispatch.order_id, "dispatch": a.dispatch.code,
             "quantity": number(a.quantity), "returned": number(returned.get(a.pk, 0)), "at": when(a.dispatch.dispatched_at),
             "location": str(a.location), "order_status": a.dispatch.order.get_status_display()}
            for a in allocations],
        "outstanding": [
            {"customer": str(r.line.order.customer), "order": r.line.order.code, "order_id": r.line.order_id,
             "reserved": number(r.quantity), "location": str(r.location), "requested": day(r.line.order.requested_date),
             "order_status": r.line.order.get_status_display(), "reallocate": not batch.sendable}
            for r in reservations],
        "cases": [
            {"code": c.code, "status": c.get_status_display(), "raised_by": str(c.raised_by), "raised": when(c.raised_at),
             "location": str(c.location), "reason": c.reason,
             "decisions": [{"action": d.get_action_display(), "by": str(d.decided_by), "at": when(d.decided_at), "reason": d.reason}
                           for d in c.decisions.all()]}
            for c in batch.cases.select_related("raised_by", "location").prefetch_related("decisions__decided_by").order_by("id")],
        "notes": [
            {"by": str(n.written_by), "at": when(n.written_at), "text": n.text}
            for n in batch.notes.filter(archived_at=None).select_related("written_by")],
    }

    missing = []
    if not receipts:
        missing.append("Receipts: no delivery is recorded for this batch.")
    if not movements:
        missing.append("Movement history: no stock movement is recorded for this batch.")
    else:
        for p in reconcile(batch):
            missing.append(
                f"Remaining stock: {p['location']} shows {number(p['balance'].on_hand)} on hand, but its movements add up to "
                f"{number(p['on_hand'])}.")
        moved = {m.allocation_id for m in movements if m.type == StockMovement.Type.DISPATCH}
        for a in allocations:
            if a.pk not in moved:
                missing.append(f"Movement history: dispatch {a.dispatch.code} has no stock movement.")
        if any(m.type == StockMovement.Type.DISPATCH and m.allocation_id is None for m in movements):
            missing.append("Orders supplied: a dispatch movement isn't linked to a customer order.")
    if batch.product.expiry_required and not batch.expiry_date:
        missing.append("Batch details: the expiry date is missing.")
    return content, missing
