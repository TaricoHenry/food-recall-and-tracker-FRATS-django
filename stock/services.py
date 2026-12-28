"""Every change to stock goes through here.

Order of locks, always the same so requests can't deadlock: order row, then batch rows (by id), then balances.
Holding the batch row means nobody else can change that batch's stock, holds or reservations.
"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from accounts.permissions import demand
from core.audit import record, record_change, snapshot
from core.errors import RuleError

from .models import (
    BatchReceipt, RestrictionDecision, StockAdjustment, StockBalance, StockMovement, StockRestriction, StockTransfer,
    SupplierBatch,
)

T = StockMovement.Type
ZERO = Decimal(0)

# type: (on hand at origin, withheld at origin, on hand at destination)
EFFECTS = {
    T.RECEIPT: (0, 0, 1),
    T.TRANSFER_SENT: (-1, 0, 0),
    T.TRANSFER_RECEIVED: (0, 0, 1),
    T.TRANSFER_RETURNED: (0, 0, 1),
    T.TRANSFER_LOST: (0, 0, 0),
    T.ADJUST_UP: (0, 0, 1),
    T.ADJUST_DOWN: (-1, 0, 0),
    T.DISPATCH: (-1, 0, 0),
    T.CUSTOMER_RETURN: (0, 0, 1),
    T.WITHHOLD: (0, 1, 0),
    T.RELEASE: (0, -1, 0),
    T.DISPOSAL: (-1, -1, 0),
    T.SUPPLIER_RETURN: (-1, -1, 0),
}
NEEDS_ORIGIN = {t for t, (a, b, _) in EFFECTS.items() if a or b}
NEEDS_DESTINATION = {t for t, (_, _, c) in EFFECTS.items() if c}


def show(quantity):
    return f"{Decimal(quantity).normalize():,f}"


def lock_batches(ids):
    """Lock these batches in id order, then read them fresh."""
    list(SupplierBatch.objects.select_for_update().filter(pk__in=set(ids)).order_by("pk").values_list("pk"))
    return {b.pk: b for b in SupplierBatch.objects.select_related("product", "supplier").filter(pk__in=set(ids))}


def lock_batch(batch):
    return lock_batches([batch.pk])[batch.pk]


def balance_for(batch, location):
    """The balance row, locked. The batch must already be locked."""
    balance = StockBalance.objects.select_for_update().filter(batch=batch, location=location).first()
    if balance is None:
        balance = StockBalance.objects.create(
            batch=batch, location=location, on_hold=batch.cases.filter(status__in=["suspected", "attention", "confirmed"]).exists())
    balance.batch, balance.location = batch, location
    return balance


def post(batch, type, quantity, user, *, origin=None, destination=None, reference="", reason="", **links):
    """Add one movement and update the balances with it. The only writer of either."""
    if quantity <= 0:
        raise RuleError("The quantity must be more than zero.", field="quantity")
    if (type in NEEDS_ORIGIN and origin is None) or (type in NEEDS_DESTINATION and destination is None):
        raise RuleError("A location is needed for this movement.")
    origin_on_hand, origin_withheld, destination_on_hand = EFFECTS[type]
    if origin_on_hand or origin_withheld:
        balance = balance_for(batch, origin)
        on_hand = balance.on_hand + origin_on_hand * quantity
        withheld = balance.withheld + origin_withheld * quantity
        if on_hand < 0 or withheld < 0 or on_hand < withheld + balance.reserved:
            raise RuleError(
                f"{origin} holds {show(balance.on_hand)} {batch.product.unit} of {batch}, with {show(balance.free)} free to move. "
                f"{show(quantity)} can't be taken.", field="quantity")
        balance.on_hand, balance.withheld = on_hand, withheld
        balance.save(update_fields=["on_hand", "withheld"])
    if destination_on_hand:
        balance = balance_for(batch, destination)
        balance.on_hand += quantity
        balance.save(update_fields=["on_hand"])
    return StockMovement.objects.create(
        batch=batch, type=type, quantity=quantity, user=user, origin=origin, destination=destination,
        reference=reference, reason=reason, **links)


def refresh_status(batch, user, detail=""):
    """Work out the batch status from its open cases and inspection flag. The batch must be locked."""
    statuses = set(batch.cases.values_list("status", flat=True))
    if "confirmed" in statuses:
        new = SupplierBatch.Status.RECALLED
    elif batch.inspection_hold or statuses & {"suspected", "attention"}:
        new = SupplierBatch.Status.ON_HOLD
    else:
        new = SupplierBatch.Status.AVAILABLE
    if new != batch.status:
        old, batch.status = batch.get_status_display(), new
        batch.save(update_fields=["status"])
        record(user, "batch_status_changed", batch, changes={"status": [old, batch.get_status_display()]}, detail=detail)
    if not statuses & {"suspected", "attention", "confirmed"}:
        batch.balances.filter(on_hold=True).update(on_hold=False)


# ---------------------------------------------------------------- receiving

@transaction.atomic
def receive(user, *, supplier, product, supplier_code, location, quantity, unit, received_on, delivery_reference,
            expiry_date=None, best_before_date=None, expected_quantity=None):
    demand(user, "stock.receive", location)
    if quantity <= 0:
        raise RuleError("The quantity received must be more than zero.", field="quantity")
    if unit.strip().lower() != product.unit.strip().lower():
        raise RuleError(f"{product} is measured in {product.unit}. Enter the quantity in {product.unit}.", field="unit")
    if received_on > timezone.localdate():
        raise RuleError("The received date can't be in the future.", field="received_on")
    for thing, field in ((supplier, "supplier"), (product, "product"), (location, "location")):
        if not thing.is_active:
            raise RuleError(f"{thing} is inactive.", field=field)
    batch, created = SupplierBatch.objects.get_or_create(
        supplier=supplier, product=product, supplier_code=supplier_code,
        defaults={
            "expiry_date": expiry_date, "best_before_date": best_before_date, "first_received_on": received_on,
            "inspection_hold": product.expiry_required and expiry_date is None,
        })
    batch = lock_batch(batch)
    before = snapshot(batch)
    if created:
        record(user, "batch_created", batch, location=location, changes=before)
    else:
        same = BatchReceipt.objects.filter(
            batch=batch, location=location, delivery_reference=delivery_reference, received_on=received_on, quantity=quantity).first()
        if same:
            raise RuleError(f"This delivery is already recorded as {same}. Nothing was added.", field="delivery_reference")
        for field, value in (("expiry_date", expiry_date), ("best_before_date", best_before_date)):
            known = getattr(batch, field)
            if value and known and value != known:
                raise RuleError(
                    f"{batch} is already recorded with {field.replace('_', ' ')} {known:%-d %b %Y}. Check the label, "
                    "or ask a manager to correct the batch.", field=field)
            if value and not known:
                setattr(batch, field, value)
        batch.first_received_on = min(filter(None, [batch.first_received_on, received_on]))
        batch.save()
        record_change(user, "batch_updated", batch, before, location=location)
    refresh_status(batch, user, "Expiry date is missing" if batch.inspection_hold else "")
    receipt = BatchReceipt.objects.create(
        batch=batch, location=location, quantity=quantity, unit=product.unit, expected_quantity=expected_quantity,
        received_on=received_on, delivery_reference=delivery_reference, recorded_by=user)
    post(batch, T.RECEIPT, quantity, user, destination=location, reference=delivery_reference, receipt=receipt)
    record(user, "receipt_recorded", receipt, location=location, changes={
        "batch": batch, "quantity": quantity, "expected": expected_quantity, "difference": receipt.difference})
    return receipt


@transaction.atomic
def correct_dates(user, batch, *, expiry_date, best_before_date, reason):
    """A manager corrects the dates; this also clears a missing-expiry hold (FR-019)."""
    demand(user, "stock.release")
    batch = lock_batch(batch)
    before = snapshot(batch)
    if batch.product.expiry_required and not expiry_date:
        raise RuleError(f"{batch.product} needs an expiry date.", field="expiry_date")
    batch.expiry_date, batch.best_before_date = expiry_date, best_before_date
    batch.inspection_hold = False
    batch.save()
    record_change(user, "batch_corrected", batch, before, detail=reason)
    refresh_status(batch, user, reason)
    return batch


# ---------------------------------------------------------------- transfers

@transaction.atomic
def send_transfer(user, batch, *, source, destination, quantity, note="", authorise_held=False):
    demand(user, "stock.transfer", source)
    if source == destination:
        raise RuleError("Choose two different locations.", field="destination")
    batch = lock_batch(batch)
    held = batch.status != SupplierBatch.Status.AVAILABLE
    if batch.status == SupplierBatch.Status.RECALLED:
        raise RuleError(f"{batch} is Recalled, so it can't be moved. Withhold it for disposal or return to the supplier.")
    if held:
        if not user.can("stock.move_held"):
            raise PermissionDenied(f"{batch} is On hold. Only a manager can authorise moving it.")
        if not (authorise_held and note.strip()):
            raise RuleError(f"{batch} is On hold. Tick the authorisation and give a reason to move it.", field="authorise_held")
    transfer = StockTransfer.objects.create(
        batch=batch, source=source, destination=destination, quantity=quantity, note=note, held_move=held, sent_by=user)
    post(batch, T.TRANSFER_SENT, quantity, user, origin=source, destination=destination, reference=transfer.code,
         reason=note, transfer=transfer)
    record(user, "transfer_sent", transfer, location=source, changes={
        "batch": batch, "quantity": quantity, "from": source, "to": destination, "authorised held move": held})
    return transfer


def _lock_transfer(transfer):
    batch = lock_batch(transfer.batch)
    transfer = StockTransfer.objects.select_for_update().get(pk=transfer.pk)
    transfer.batch = batch
    return transfer


@transaction.atomic
def receive_transfer(user, transfer, *, quantity, damaged=ZERO, note=""):
    """Confirm what arrived. Anything short or damaged stays open for a manager (FR-028, FR-029)."""
    demand(user, "stock.transfer", transfer.destination)
    transfer = _lock_transfer(transfer)
    if transfer.status != StockTransfer.Status.IN_TRANSIT:
        raise RuleError(f"{transfer} has already been received.")
    if quantity < 0 or damaged < 0 or damaged > quantity:
        raise RuleError("The damaged quantity must be part of the quantity received.", field="damaged")
    if quantity > transfer.quantity:
        raise RuleError(
            f"Only {show(transfer.quantity)} was sent. Confirm that amount, then request an adjustment for the extra.", field="quantity")
    transfer.received, transfer.damaged = quantity, damaged
    transfer.received_by, transfer.received_at = user, timezone.now()
    complete = quantity == transfer.quantity and not damaged
    transfer.status = StockTransfer.Status.COMPLETED if complete else StockTransfer.Status.DISCREPANCY
    transfer.save()
    if quantity:
        post(transfer.batch, T.TRANSFER_RECEIVED, quantity, user, origin=transfer.source, destination=transfer.destination,
             reference=transfer.code, reason=note, transfer=transfer)
    if damaged:
        _withhold(user, transfer.batch, transfer.destination, StockRestriction.Kind.DAMAGED, damaged,
                  f"Damaged on arrival, {transfer}. {note}".strip())
    record(user, "transfer_received", transfer, location=transfer.destination, detail=note, changes={
        "sent": transfer.quantity, "received": quantity, "damaged": damaged, "still in transit": transfer.in_transit})
    return transfer


RESOLUTIONS = {
    "arrived": "The rest arrived later",
    "returned": "The rest went back to the source",
    "lost": "Write off the rest as lost or damaged",
    "accepted": "Nothing missing: accept the damage recorded",
}


@transaction.atomic
def resolve_transfer(user, transfer, *, resolution, reason):
    demand(user, "stock.resolve", transfer.destination)
    transfer = _lock_transfer(transfer)
    if transfer.status != StockTransfer.Status.DISCREPANCY:
        raise RuleError(f"{transfer} has no open discrepancy.")
    if not reason.strip():
        raise RuleError("Give a reason for the resolution.", field="reason")
    missing = transfer.in_transit
    if (resolution == "accepted") != (missing == 0):
        raise RuleError(
            f"{show(missing)} is still in transit. Say what happened to it." if missing else "Nothing is missing on this transfer.",
            field="resolution")
    common = {"reference": transfer.code, "reason": reason, "transfer": transfer, "origin": transfer.source}
    if resolution == "arrived":
        transfer.received += missing
        post(transfer.batch, T.TRANSFER_RECEIVED, missing, user, destination=transfer.destination, **common)
    elif resolution == "returned":
        transfer.returned = missing
        post(transfer.batch, T.TRANSFER_RETURNED, missing, user, **{**common, "origin": transfer.destination},
             destination=transfer.source)
    elif resolution == "lost":
        transfer.lost = missing
        post(transfer.batch, T.TRANSFER_LOST, missing, user, destination=transfer.destination, **common)
    transfer.status = StockTransfer.Status.COMPLETED
    transfer.resolution, transfer.resolution_reason = resolution, reason
    transfer.resolved_by, transfer.resolved_at = user, timezone.now()
    transfer.save()
    record(user, "transfer_resolved", transfer, location=transfer.destination, detail=reason,
           changes={"resolution": RESOLUTIONS[resolution], "quantity": missing})
    return transfer


# ---------------------------------------------------------------- adjustments

@transaction.atomic
def request_adjustment(user, batch, *, location, change, reason, corrects=None):
    demand(user, "stock.adjust", location)
    if not change:
        raise RuleError("Enter how much to add or take off.", field="change")
    if not reason.strip():
        raise RuleError("Give a reason for the adjustment.", field="reason")
    balance = StockBalance.objects.filter(batch=batch, location=location).first()
    on_hand = balance.on_hand if balance else ZERO
    if on_hand + change < 0:
        raise RuleError(f"{location} holds {show(on_hand)}, so {show(-change)} can't be taken off.", field="change")
    adjustment = StockAdjustment.objects.create(
        batch=batch, location=location, change=change, reason=reason, corrects=corrects, requested_by=user)
    record(user, "adjustment_requested", adjustment, location=location, detail=reason, changes={"batch": batch, "change": change})
    return adjustment


@transaction.atomic
def decide_adjustment(user, adjustment, *, approve, note=""):
    demand(user, "stock.approve", adjustment.location)
    batch = lock_batch(adjustment.batch)
    adjustment = StockAdjustment.objects.select_for_update().get(pk=adjustment.pk)
    if adjustment.status != StockAdjustment.Status.PENDING:
        raise RuleError(f"{adjustment} has already been decided.")
    adjustment.decided_by, adjustment.decided_at, adjustment.decision_note = user, timezone.now(), note
    if approve:
        change, location = adjustment.change, adjustment.location
        if change < 0:
            free_up(user, batch, location, -change, f"Stock count {adjustment}")
        post(batch, T.ADJUST_UP if change > 0 else T.ADJUST_DOWN, abs(change), user,
             origin=location if change < 0 else None, destination=location if change > 0 else None,
             reference=adjustment.code, reason=adjustment.reason, adjustment=adjustment)
        adjustment.status = StockAdjustment.Status.APPLIED
    else:
        if not note.strip():
            raise RuleError("Give a reason for rejecting this.", field="note")
        adjustment.status = StockAdjustment.Status.REJECTED
    adjustment.save()
    record(user, "adjustment_approved" if approve else "adjustment_rejected", adjustment, location=adjustment.location,
           detail=note, changes={"batch": batch, "change": adjustment.change, "requested by": adjustment.requested_by})
    return adjustment


# ---------------------------------------------------------------- withheld stock

def free_up(user, batch, location, needed, why):
    """Take reservations back, newest order first, when stock they rely on is no longer usable."""
    from orders.services import take_reservations

    balance = balance_for(batch, location)
    if balance.on_hand - balance.withheld < needed:
        raise RuleError(
            f"{location} holds {show(balance.on_hand - balance.withheld)} of {batch} that isn't already withheld, "
            f"so {show(needed)} isn't possible.", field="quantity")
    if balance.free < needed:
        take_reservations(user, batch, location, needed - balance.free, why)


def _withhold(user, batch, location, kind, quantity, reason):
    restriction = StockRestriction.objects.create(
        batch=batch, location=location, kind=kind, quantity=quantity, remaining=quantity, reason=reason, created_by=user)
    post(batch, T.WITHHOLD, quantity, user, origin=location, reference=restriction.code, reason=reason, restriction=restriction)
    return restriction


@transaction.atomic
def withhold(user, batch, *, location, kind, quantity, reason):
    demand(user, "stock.withhold", location)
    if quantity <= 0:
        raise RuleError("The quantity must be more than zero.", field="quantity")
    if not reason.strip():
        raise RuleError("Give a reason.", field="reason")
    batch = lock_batch(batch)
    free_up(user, batch, location, quantity, f"Stock withheld at {location}")
    restriction = _withhold(user, batch, location, kind, quantity, reason)
    record(user, "stock_withheld", restriction, location=location, detail=reason,
           changes={"batch": batch, "kind": restriction.get_kind_display(), "quantity": quantity})
    return restriction


@transaction.atomic
def decide_restriction(user, restriction, *, action, quantity, reason, evidence):
    """Release, dispose of or return withheld stock. Managers only, with reason and evidence (FR-035)."""
    demand(user, "stock.release", restriction.location)
    if not reason.strip():
        raise RuleError("Give a reason.", field="reason")
    if not evidence.strip():
        raise RuleError("Record the evidence for this decision.", field="evidence")
    batch = lock_batch(restriction.batch)
    restriction = StockRestriction.objects.select_for_update().get(pk=restriction.pk)
    if not 0 < quantity <= restriction.remaining:
        raise RuleError(f"{show(restriction.remaining)} is still withheld. Enter that amount or less.", field="quantity")
    if action == RestrictionDecision.Action.RELEASE and batch.status != SupplierBatch.Status.AVAILABLE:
        raise RuleError(f"{batch} is {batch.get_status_display()}. Withheld stock can't be released until that is decided.")
    decision = RestrictionDecision.objects.create(
        restriction=restriction, action=action, quantity=quantity, reason=reason, evidence=evidence, decided_by=user)
    restriction.remaining -= quantity
    restriction.save(update_fields=["remaining"])
    type = {"release": T.RELEASE, "dispose": T.DISPOSAL, "supplier": T.SUPPLIER_RETURN}[action]
    post(batch, type, quantity, user, origin=restriction.location, reference=restriction.code, reason=reason, restriction=restriction)
    record(user, "withheld_stock_decided", restriction, location=restriction.location, detail=reason, changes={
        "batch": batch, "action": decision.get_action_display(), "quantity": quantity, "evidence": evidence})
    return decision


# ---------------------------------------------------------------- reading

def in_transit(batch):
    return sum((t.in_transit for t in batch.transfers.exclude(status=StockTransfer.Status.COMPLETED)), ZERO)


def eligible_balances(product, *, location=None):
    """Stock that may be sent, in the order it should be used.

    Dated products: earliest expiry first, then earliest received. Undated products: earliest received (FR-059, FR-060).
    """
    today = timezone.localdate()
    rows = (
        StockBalance.objects.filter(batch__product=product, batch__status=SupplierBatch.Status.AVAILABLE, on_hold=False, on_hand__gt=0)
        .filter(Q(batch__expiry_date=None) | Q(batch__expiry_date__gte=today))
        .filter(Q(batch__best_before_date=None) | Q(batch__best_before_date__gte=today))
        .select_related("batch__product", "batch__supplier", "location")
    )
    if location is not None:
        rows = rows.filter(location=location)
    far = timezone.datetime.max.date()

    def rank(balance):
        b = balance.batch
        received = b.first_received_on or far
        if not product.expiry_required:
            return (received, b.pk)
        return (b.expiry_date or b.best_before_date or far, received, b.pk)

    return sorted(rows, key=rank)


def reconcile(batch=None):
    """Recalculate every balance from the movements and list any that differ (FR-038)."""
    movements, balances = StockMovement.objects.all(), StockBalance.objects.select_related("batch", "location")
    if batch is not None:
        movements, balances = movements.filter(batch=batch), balances.filter(batch=batch)
    computed = {}
    for side in ("origin", "destination"):
        for row in movements.exclude(**{side: None}).order_by().values("batch_id", side, "type").annotate(total=Sum("quantity")):
            on_hand, withheld, arriving = EFFECTS[row["type"]]
            if side == "destination":
                on_hand, withheld = arriving, 0
            entry = computed.setdefault((row["batch_id"], row[side]), [ZERO, ZERO])
            entry[0] += on_hand * row["total"]
            entry[1] += withheld * row["total"]
    from orders.models import StockReservation

    reservations = StockReservation.objects.all() if batch is None else StockReservation.objects.filter(batch=batch)
    reserved = {(r["batch_id"], r["location_id"]): r["total"]
                for r in reservations.order_by().values("batch_id", "location_id").annotate(total=Sum("quantity"))}
    problems = []
    for balance in balances:
        key = (balance.batch_id, balance.location_id)
        on_hand, withheld = computed.pop(key, (ZERO, ZERO))
        expected = (on_hand, withheld, reserved.get(key, ZERO))
        if expected != (balance.on_hand, balance.withheld, balance.reserved):
            problems.append({"batch": balance.batch, "location": balance.location, "balance": balance,
                             "on_hand": expected[0], "withheld": expected[1], "reserved": expected[2]})
    return problems
