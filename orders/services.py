"""Orders, reservations, dispatch and returns. See stock/services.py for the locking order."""

from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.permissions import demand
from core.audit import record
from core.errors import RuleError
from stock.models import StockBalance, StockMovement, StockRestriction, SupplierBatch
from stock.services import _withhold, balance_for, eligible_balances, lock_batch, lock_batches, post, show

from .models import CustomerOrder, CustomerReturn, Dispatch, DispatchAllocation, OrderLine, StockReservation

Status = CustomerOrder.Status
ZERO = Decimal(0)


def _change(reservation, delta):
    """Change one reservation and the two totals that depend on it."""
    StockReservation.objects.filter(pk=reservation.pk).update(quantity=F("quantity") + delta)
    OrderLine.objects.filter(pk=reservation.line_id).update(reserved=F("reserved") + delta)
    StockBalance.objects.filter(batch_id=reservation.batch_id, location_id=reservation.location_id).update(
        reserved=F("reserved") + delta)
    reservation.quantity += delta


def _lock_order(order, *, products=False, batch_ids=()):
    """Lock the order, then every batch it may touch. Returns the order with fresh lines."""
    order = CustomerOrder.objects.select_for_update().get(pk=order.pk)
    ids = set(batch_ids) | set(
        StockReservation.objects.filter(line__order=order, quantity__gt=0).values_list("batch_id", flat=True))
    if products:
        ids |= set(StockBalance.objects.filter(
            location=order.location_id, on_hand__gt=0, batch__product__order_lines__order=order).values_list("batch_id", flat=True))
    return order, lock_batches(ids)


def _lines(order):
    lines = list(OrderLine.objects.filter(order=order).select_related("product"))
    for line in lines:
        line.order = order
    return lines


def _reserve(line, location):
    """Reserve what is eligible at the order's warehouse, up to what the line still needs (FR-048)."""
    needed = line.quantity - line.dispatched - line.reserved
    for balance in eligible_balances(line.product, location=location):
        if needed <= 0:
            break
        take = min(needed, balance.free)
        if take <= 0:
            continue
        reservation, _ = StockReservation.objects.get_or_create(
            line=line, batch=balance.batch, location=location, defaults={"quantity": 0})
        _change(reservation, take)
        needed -= take
    line.refresh_from_db(fields=["reserved"])


def _release(line, amount=None):
    """Give back this line's reservations (all of them, or `amount`), unusable batches first."""
    rows = list(line.reservations.filter(quantity__gt=0).select_related("batch"))
    rows.sort(key=lambda r: (r.batch.sendable, -r.pk))
    left = line.reserved if amount is None else amount
    for row in rows:
        take = min(left, row.quantity)
        if take > 0:
            _change(row, -take)
            left -= take
    line.refresh_from_db(fields=["reserved"])


def take_reservations(user, batch, location, amount, why):
    """Another process needs stock that is reserved. The batch must be locked."""
    rows = StockReservation.objects.filter(batch=batch, location=location, quantity__gt=0).select_related("line__order")
    for row in rows.order_by("-pk"):
        if amount <= 0:
            return
        take = min(amount, row.quantity)
        _change(row, -take)
        StockReservation.objects.filter(pk=row.pk).update(taken_reason=why[:200])
        record(user, "reservation_taken", row.line.order, location=location, detail=why,
               changes={"batch": batch, "quantity": take})
        amount -= take


def _set_status(order, user):
    lines = _lines(order)
    if all(line.dispatched >= line.quantity for line in lines):
        new = Status.FULL
    elif any(line.dispatched for line in lines):
        new = Status.PARTIAL
    else:
        new = Status.PENDING
    if new != order.status:
        old, order.status = order.get_status_display(), new
        order.save(update_fields=["status"])
        record(user, "order_status_changed", order, location=order.location, changes={"status": [old, order.get_status_display()]})


# ---------------------------------------------------------------- orders

@transaction.atomic
def save_draft(user, order, *, customer, location, requested_date, lines, notes=""):
    """Create a draft, or replace the contents of one. Drafts never reserve stock (FR-047)."""
    demand(user, "orders.edit", location)
    if not lines:
        raise RuleError("Add at least one product.")
    if len({p.pk for p, _ in lines}) != len(lines):
        raise RuleError("Each product can appear once. Combine the quantities.")
    for product, quantity in lines:
        if quantity <= 0:
            raise RuleError(f"Enter a quantity above zero for {product}.")
    creating = order is None
    if creating:
        order = CustomerOrder(created_by=user)
    else:
        order = CustomerOrder.objects.select_for_update().get(pk=order.pk)
        if order.status != Status.DRAFT:
            raise RuleError("Only a draft can be rewritten. Change the quantities on the order instead.")
    order.customer, order.location, order.requested_date, order.notes = customer, location, requested_date, notes
    order.save()
    order.lines.all().delete()
    for product, quantity in lines:
        OrderLine.objects.create(order=order, product=product, quantity=quantity)
    record(user, "order_created" if creating else "order_updated", order, location=location, changes={
        "customer": customer, "requested delivery date": requested_date,
        "lines": [f"{product} x {show(quantity)}" for product, quantity in lines]})
    return order


def blocked_here(product, location):
    """Why stock that is on the shelf can't be used: each batch by name, with its status (NFR-S3)."""
    rows = StockBalance.objects.filter(batch__product=product, location=location, on_hand__gt=0).select_related("batch").order_by("batch_id")
    return [text for row in rows if (text := row.batch.block_text())]


@transaction.atomic
def delete_draft(user, order):
    """Only a draft can be deleted: nothing was promised or sent. Its contents stay in the history."""
    demand(user, "orders.edit", order.location)
    order = CustomerOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != Status.DRAFT:
        raise RuleError(f"{order} is {order.get_status_display()}, so it can't be deleted. "
                        + ("Cancel it instead." if order.status == Status.PENDING else "It stays in the records."))
    record(user, "order_deleted", order, location=order.location, changes={
        "customer": order.customer, "requested delivery date": order.requested_date,
        "lines": [f"{line.product} x {show(line.quantity)}" for line in _lines(order)]})
    order.delete()


@transaction.atomic
def confirm_order(user, order):
    demand(user, "orders.edit", order.location)
    order, _ = _lock_order(order, products=True)
    if order.status != Status.DRAFT:
        raise RuleError(f"{order} is {order.get_status_display()}, so it can't be confirmed.")
    order.status, order.confirmed_at = Status.PENDING, timezone.now()
    order.save(update_fields=["status", "confirmed_at"])
    lines = _lines(order)
    for line in lines:
        _reserve(line, order.location)
    empty = [line.product for line in lines if not line.reserved]
    if empty:
        names = ", ".join(map(str, empty))
        blocked = [text for product in empty for text in blocked_here(product, order.location)]
        raise RuleError(" ".join([f"{order.location} has no available stock of {names}, so nothing was confirmed or reserved.", *blocked]),
                        blocked=bool(blocked))
    record(user, "order_confirmed", order, location=order.location, changes={
        str(line.product): f"ordered {show(line.quantity)}, reserved {show(line.reserved)}, unallocated {show(line.unallocated)}"
        for line in lines})
    return order


@transaction.atomic
def cancel_order(user, order, reason):
    demand(user, "orders.edit", order.location)
    order, _ = _lock_order(order)
    if order.status not in (Status.DRAFT, Status.PENDING):
        raise RuleError(
            f"{order} is {order.get_status_display()}, so it can't be cancelled."
            + (" Reduce the quantities to what was sent to close it." if order.status == Status.PARTIAL else ""))
    for line in _lines(order):
        _release(line)
    old, order.status = order.get_status_display(), Status.CANCELLED
    order.save(update_fields=["status"])
    record(user, "order_cancelled", order, location=order.location, detail=reason, changes={"status": [old, "Cancelled"]})
    return order


@transaction.atomic
def change_quantity(user, line, quantity):
    """Raise or lower one line of a confirmed order (FR-051)."""
    order = line.order
    demand(user, "orders.edit", order.location)
    order, _ = _lock_order(order, products=True)
    if not order.is_open:
        raise RuleError(f"{order} is {order.get_status_display()}, so its quantities can't change.")
    line = next(item for item in _lines(order) if item.pk == line.pk)
    if quantity <= 0 or quantity < line.dispatched:
        raise RuleError(f"{show(line.dispatched)} of {line.product} has already gone out. Enter that amount or more, above zero.")
    old = line.quantity
    excess = line.dispatched + line.reserved - quantity
    if excess > 0:
        _release(line, excess)
    line.quantity = quantity
    line.save(update_fields=["quantity"])
    if quantity > old:
        _reserve(line, order.location)
    record(user, "order_quantity_changed", order, location=order.location, changes={str(line.product): [old, quantity]})
    _set_status(order, user)
    return order


@transaction.atomic
def reallocate(user, order):
    """Swap reservations on batches that can no longer be sent, and fill gaps from eligible stock (FR-063)."""
    demand(user, "orders.edit", order.location)
    order, _ = _lock_order(order, products=True)
    if not order.is_open:
        raise RuleError(f"{order} is {order.get_status_display()}.")
    result = {}
    for line in _lines(order):
        for row in line.reservations.filter(quantity__gt=0).select_related("batch"):
            if not row.batch.sendable:
                _change(row, -row.quantity)
        line.reservations.exclude(taken_reason="").update(taken_reason="")
        line.refresh_from_db(fields=["reserved"])
        _reserve(line, order.location)
        result[str(line.product)] = f"reserved {show(line.reserved)}, unallocated {show(line.unallocated)}"
    record(user, "order_reallocated", order, location=order.location, changes=result)
    return order


def blocked_batch(prefix="batch__"):
    today = timezone.localdate()
    return (~Q(**{prefix + "status": SupplierBatch.Status.AVAILABLE})
            | Q(**{prefix + "expiry_date__lt": today}) | Q(**{prefix + "best_before_date__lt": today}))


def needing_reallocation():
    """Open orders relying on stock that can't be sent any more. Worked out live, so dates need no nightly job."""
    rows = StockReservation.objects.filter(line__order__status__in=CustomerOrder.OPEN).filter(
        (Q(quantity__gt=0) & blocked_batch()) | ~Q(taken_reason=""))
    return CustomerOrder.objects.filter(pk__in=rows.values("line__order_id"))


# ---------------------------------------------------------------- dispatch

@transaction.atomic
def dispatch_order(user, order, picks, *, note="", send_available=False):
    """Record what physically leaves. `picks` is a list of (line id, batch id, location, quantity).

    Everything is checked again here under lock. Any blocked batch refuses the whole dispatch. A shortage refuses it too,
    unless `send_available` is set, in which case the quantity that exists goes out and the rest stays outstanding (FR-064).
    """
    demand(user, "orders.dispatch", *{location for _, _, location, _ in picks})
    picks = [p for p in picks if p[3] > 0]
    if not picks:
        raise RuleError("Enter the quantity sent from at least one batch.")
    order, batches = _lock_order(order, batch_ids=[p[1] for p in picks])
    if not order.is_open:
        raise RuleError(f"{order} is {order.get_status_display()}, so nothing can be dispatched against it.")
    lines = {line.pk: line for line in _lines(order)}
    problems, shortages, plan, per_line = [], [], [], {}
    for line_id, batch_id, location, quantity in picks:
        line, batch = lines.get(line_id), batches.get(batch_id)
        if line is None or batch is None or batch.product_id != line.product_id:
            raise RuleError("The chosen batch doesn't belong to a product on this order.")
        if text := batch.block_text():
            problems.append(text)
            continue
        balance = balance_for(batch, location)
        if balance.on_hold:
            problems.append(f"{batch} is On hold at {location}, so it can't be sent to a customer.")
            continue
        own = line.reservations.filter(batch=batch, location=location).first()
        usable = balance.free + (own.quantity if own else ZERO)
        if quantity > usable:
            shortages.append(
                f"{location} has {show(usable)} {line.product.unit} of {batch} available for this order. "
                f"You entered {show(quantity)}, which is {show(quantity - usable)} short.")
            quantity = usable
        per_line[line_id] = per_line.get(line_id, ZERO) + quantity
        if quantity > 0:
            plan.append((line, batch, location, quantity, own))
    for line_id, total in per_line.items():
        if total > lines[line_id].outstanding:
            problems.append(f"Only {show(lines[line_id].outstanding)} of {lines[line_id].product} is outstanding, not {show(total)}.")
    if problems:
        raise RuleError(" ".join(dict.fromkeys(problems)), blocked=True)
    if shortages and not (send_available and plan):
        raise RuleError(" ".join(shortages), blocked=True, shortage=bool(plan))

    dispatch = Dispatch.objects.create(order=order, dispatched_at=timezone.now(), dispatched_by=user, note=note)
    sent = {}
    for line, batch, location, quantity, own in plan:
        if own and own.quantity:
            _change(own, -min(own.quantity, quantity))
        allocation = DispatchAllocation.objects.create(
            dispatch=dispatch, line=line, batch=batch, location=location, quantity=quantity)
        post(batch, StockMovement.Type.DISPATCH, quantity, user, origin=location, reference=dispatch.code,
             reason=f"{order} for {order.customer.name}", allocation=allocation)
        line.refresh_from_db(fields=["reserved", "dispatched"])
        # Stock sent from an unreserved batch replaces a reservation elsewhere.
        excess = line.dispatched + quantity + line.reserved - line.quantity
        if excess > 0:
            _release(line, excess)
        OrderLine.objects.filter(pk=line.pk).update(dispatched=F("dispatched") + quantity)
        sent[f"{line.product} from {batch} at {location}"] = quantity
    record(user, "dispatch_recorded", dispatch, location=plan[0][2], detail=note, changes={"order": order, **sent})
    _set_status(order, user)
    return dispatch


@transaction.atomic
def record_return(user, allocation, *, location, quantity, reason):
    """Returned goods come back quarantined. Only a manager's decision can make them available (FR-054)."""
    demand(user, "orders.return", location)
    if not reason.strip():
        raise RuleError("Give a reason for the return.", field="reason")
    batch = lock_batch(allocation.batch)
    allocation = DispatchAllocation.objects.get(pk=allocation.pk)
    if not 0 < quantity <= allocation.returnable:
        raise RuleError(f"Up to {show(allocation.returnable)} from this dispatch can be returned.", field="quantity")
    order = allocation.dispatch.order
    post(batch, StockMovement.Type.CUSTOMER_RETURN, quantity, user, destination=location, reference=order.code,
         reason=reason, allocation=allocation)
    restriction = _withhold(user, batch, location, StockRestriction.Kind.RETURNED, quantity,
                            f"Returned by {order.customer.name}, {order}. {reason}")
    returned = CustomerReturn.objects.create(allocation=allocation, restriction=restriction, recorded_by=user)
    record(user, "return_recorded", returned, location=location, detail=reason,
           changes={"order": order, "batch": batch, "quantity": quantity})
    return returned
