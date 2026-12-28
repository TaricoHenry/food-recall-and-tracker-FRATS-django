"""Business rules, by requirement."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from core.errors import RuleError
from core.models import AuditEntry
from orders import services as orders
from orders.models import CustomerOrder, Dispatch
from recalls import services as recalls
from recalls.models import RecallCase, RecallReport
from stock import services as stock
from stock.models import StockMovement, SupplierBatch
from tests.conftest import FAR, balance, order, receive

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def always_reconciles():
    yield
    assert stock.reconcile() == []


def fresh(obj):
    return type(obj).objects.get(pk=obj.pk)


def shelf(batch, location):
    b = balance(batch, location)
    return b.on_hand, b.reserved, b.withheld, b.available


# ---------------------------------------------------------------- receiving

def test_same_code_from_two_suppliers_is_two_batches_and_zeros_are_kept(w):  # FR-011, FR-012
    a = receive(w.staff, w.milk, w.supplier, w.linden, 5, code="00742").batch
    b = receive(w.staff, w.milk, w.other_supplier, w.linden, 5, code="00742").batch
    c = receive(w.staff, w.milk, w.supplier, w.linden, 5, code="742").batch
    assert len({a.pk, b.pk, c.pk}) == 3 and fresh(a).supplier_code == "00742"


def test_missing_required_expiry_holds_the_batch_until_a_manager_corrects_it(w):  # FR-019
    batch = receive(w.staff, w.milk, w.supplier, w.linden, 5, expiry=None).batch
    assert batch.inspection_hold and shelf(batch, w.linden)[3] == 0
    receive(w.staff, w.milk, w.supplier, w.linden, 5, expiry=FAR)
    assert fresh(batch).status == "on_hold"  # staff adding the date doesn't release it
    with pytest.raises(PermissionDenied):
        stock.correct_dates(w.staff, batch, expiry_date=FAR, best_before_date=None, reason="x")
    stock.correct_dates(w.manager, batch, expiry_date=FAR, best_before_date=None, reason="Checked the carton")
    assert shelf(batch, w.linden) == (10, 0, 0, 10)


def test_undated_product_needs_no_expiry(w):  # FR-003
    assert receive(w.staff, w.salt, w.supplier, w.linden, 5).batch.status == "available"


@pytest.mark.parametrize("change,field", [
    ({"quantity": D(0)}, "quantity"), ({"quantity": D(-2)}, "quantity"), ({"unit": "kg"}, "unit"),
    ({"received_on": date(2999, 1, 1)}, "received_on")])
def test_bad_receipts_are_refused(w, change, field):  # FR-021, FR-022
    data = dict(supplier=w.supplier, product=w.milk, supplier_code="X", location=w.linden, quantity=D(5), unit="cases",
                received_on=timezone.localdate(), delivery_reference="R", expiry_date=FAR)
    with pytest.raises(RuleError) as e, transaction.atomic():
        stock.receive(w.staff, **{**data, **change})
    assert e.value.field == field and not SupplierBatch.objects.exists()


def test_expected_difference_is_noted_and_only_the_delivered_quantity_counts(w):  # FR-020
    r = receive(w.staff, w.milk, w.supplier, w.linden, 8, expected_quantity=D(10))
    assert r.difference == -2 and shelf(r.batch, w.linden)[0] == 8


def test_conflicting_dates_on_a_repeat_delivery_are_refused(w):
    receive(w.staff, w.milk, w.supplier, w.linden, 8)
    with pytest.raises(RuleError, match="already recorded with expiry date"), transaction.atomic():
        receive(w.staff, w.milk, w.supplier, w.linden, 8, expiry=date(2028, 1, 1))


def test_receipt_into_a_held_batch_is_held_too(w):  # FR-066
    batch = receive(w.staff, w.milk, w.supplier, w.linden, 5).batch
    recalls.flag_batch(w.staff, batch, location=w.linden, reason="Smell")
    receive(w.staff, w.milk, w.supplier, w.georgetown, 5)
    assert balance(batch, w.georgetown).on_hold and shelf(batch, w.georgetown)[3] == 0


# ---------------------------------------------------------------- transfers, adjustments, withheld stock

def test_transfer_moves_through_transit(w):  # FR-017, FR-025, FR-027
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    t = stock.send_transfer(w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(10))
    assert balance(batch, w.georgetown).on_hand == 40 and balance(batch, w.linden) is None and stock.in_transit(batch) == 10
    stock.receive_transfer(w.staff, t, quantity=D(10))
    assert balance(batch, w.linden).on_hand == 10 and SupplierBatch.objects.count() == 1


@pytest.mark.parametrize("resolution,georgetown,linden", [("arrived", 40, 10), ("returned", 42, 8), ("lost", 40, 8)])
def test_discrepancies_need_a_manager_and_a_reason(w, resolution, georgetown, linden):  # FR-028, FR-029
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    t = stock.receive_transfer(w.staff, stock.send_transfer(
        w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(10)), quantity=D(8))
    assert t.status == "discrepancy" and shelf(batch, w.linden)[3] == 8
    with pytest.raises(PermissionDenied):
        stock.resolve_transfer(w.staff, t, resolution=resolution, reason="x")
    with pytest.raises(RuleError):
        stock.resolve_transfer(w.manager, t, resolution=resolution, reason=" ")
    stock.resolve_transfer(w.manager, t, resolution=resolution, reason="Checked")
    assert (balance(batch, w.georgetown).on_hand, balance(batch, w.linden).on_hand) == (georgetown, linden)
    assert stock.in_transit(batch) == 0


def test_damage_on_arrival_is_withheld_and_needs_a_manager(w):  # FR-029, FR-032
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    t = stock.send_transfer(w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(10))
    t = stock.receive_transfer(w.staff, t, quantity=D(10), damaged=D(3))
    assert t.status == "discrepancy" and shelf(batch, w.linden) == (10, 0, 3, 7)
    assert stock.resolve_transfer(w.manager, t, resolution="accepted", reason="Pallet dropped").status == "completed"


def test_nothing_goes_below_zero_or_takes_reserved_stock(w):  # FR-039, FR-049
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    order(w.clerk, w.customer, w.georgetown, (w.milk, 6))
    for quantity in (11, 5):
        with pytest.raises(RuleError, match="can't be taken"), transaction.atomic():
            stock.send_transfer(w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(quantity))
    assert shelf(batch, w.georgetown) == (10, 6, 0, 4)


def test_held_stock_moves_only_with_a_managers_authority_and_recalled_stock_not_at_all(w):  # FR-034
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Smell")
    move = dict(source=w.georgetown, destination=w.linden, quantity=D(2))
    with pytest.raises(PermissionDenied, match="Only a manager"):
        stock.send_transfer(w.staff, batch, **move, authorise_held=True, note="x")
    with pytest.raises(RuleError, match="authorisation"):
        stock.send_transfer(w.manager, batch, **move)
    t = stock.send_transfer(w.manager, batch, **move, authorise_held=True, note="To the quarantine room")
    stock.receive_transfer(w.staff, t, quantity=D(2))
    assert t.held_move and shelf(batch, w.linden)[3] == 0
    recalls.decide(w.manager, case, action="confirm", reason="Lab result")
    with pytest.raises(RuleError, match="Recalled"):
        stock.send_transfer(w.manager, batch, **move, authorise_held=True, note="x")


def test_adjustment_waits_for_approval_and_keeps_the_original(w):  # FR-030, FR-031, FR-036
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    original = batch.movements.get()
    a = stock.request_adjustment(w.staff, batch, location=w.georgetown, change=D(-3), reason="Miscounted", corrects=original)
    assert balance(batch, w.georgetown).on_hand == 50
    with pytest.raises(PermissionDenied):
        stock.decide_adjustment(w.staff, a, approve=True)
    a = stock.decide_adjustment(w.manager, a, approve=True)
    assert balance(batch, w.georgetown).on_hand == 47
    assert [m.type for m in batch.movements.all()] == ["receipt", "adjust_down"] and fresh(original).quantity == 50
    assert all([a.batch, a.location, a.change, a.reason, a.requested_at, a.requested_by, a.decided_by])
    with pytest.raises(RuleError, match="already been decided"):
        stock.decide_adjustment(w.manager, a, approve=True)


def test_rejected_adjustment_changes_nothing(w):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    a = stock.request_adjustment(w.staff, batch, location=w.georgetown, change=D(5), reason="Found")
    stock.decide_adjustment(w.manager, a, approve=False, note="Count again")
    assert balance(batch, w.georgetown).on_hand == 50


def test_adjustment_below_reserved_stock_sends_the_order_to_reallocation(w):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 9))
    a = stock.request_adjustment(w.staff, batch, location=w.georgetown, change=D(-4), reason="Count")
    stock.decide_adjustment(w.manager, a, approve=True)
    assert shelf(batch, w.georgetown) == (6, 6, 0, 0) and o in orders.needing_reallocation()


def test_withheld_stock_leaves_available_but_not_the_total(w):  # FR-032, FR-033, FR-035
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 20).batch
    r = stock.withhold(w.staff, batch, location=w.georgetown, kind="quarantine", quantity=D(5), reason="Wet boxes")
    assert shelf(batch, w.georgetown) == (20, 0, 5, 15)
    decide = dict(action="release", quantity=D(5), reason="Dry", evidence="Inspection 12")
    with pytest.raises(PermissionDenied):
        stock.decide_restriction(w.staff, r, **decide)
    with pytest.raises(RuleError, match="evidence"):
        stock.decide_restriction(w.manager, r, **{**decide, "evidence": ""})
    case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Smell")
    with pytest.raises(RuleError, match="can't be released"):
        stock.decide_restriction(w.manager, r, **decide)
    recalls.decide(w.manager, case, action="release", reason="Safe", evidence="Lab")
    assert shelf(batch, w.georgetown) == (20, 0, 5, 15)  # releasing the batch doesn't release quarantine
    stock.decide_restriction(w.manager, r, **{**decide, "quantity": D(2)})
    stock.decide_restriction(w.manager, r, **{**decide, "action": "dispose", "quantity": D(2)})
    stock.decide_restriction(w.manager, r, **{**decide, "action": "supplier", "quantity": D(1)})
    assert shelf(batch, w.georgetown) == (17, 0, 0, 17)


# ---------------------------------------------------------------- orders and dispatch

def test_draft_reserves_nothing_and_numbers_are_unique(w):  # FR-045, FR-047
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    a = order(w.clerk, w.customer, w.georgetown, (w.milk, 4), confirm=False)
    b = order(w.clerk, w.customer, w.georgetown, (w.milk, 4), confirm=False)
    assert a.code != b.code and shelf(batch, w.georgetown) == (10, 0, 0, 10)


def test_line_with_no_stock_cannot_be_confirmed(w):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 4), confirm=False)
    with pytest.raises(RuleError, match="no available stock of MILK"), transaction.atomic():
        orders.confirm_order(w.clerk, o)
    assert fresh(o).status == "draft"


def test_picking_order(w):  # FR-059, FR-060
    today = timezone.localdate()
    days = lambda n: today - timedelta(days=n)  # noqa: E731
    late = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code="late", expiry=today + timedelta(90), on=days(9)).batch
    second = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code="soon-2", expiry=today + timedelta(30), on=days(1)).batch
    first = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code="soon-1", expiry=today + timedelta(30), on=days(3)).batch
    assert [b.batch for b in stock.eligible_balances(w.milk)] == [first, second, late]
    new = receive(w.staff, w.salt, w.supplier, w.georgetown, 5, code="new", on=days(1)).batch
    old = receive(w.staff, w.salt, w.supplier, w.georgetown, 5, code="old", on=days(8)).batch
    assert [b.batch for b in stock.eligible_balances(w.salt)] == [old, new]


def pick(o, batch, location, quantity):
    return [(o.lines.get().pk, batch.pk, location, D(str(quantity)))]


def test_partial_then_full_dispatch(w):  # FR-044, FR-046, FR-050, FR-056
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 20).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    assert fresh(o).status == "pending" and shelf(batch, w.georgetown) == (20, 10, 0, 10)
    orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 6))
    line = o.lines.get()
    assert (line.dispatched, line.outstanding, line.reserved) == (6, 4, 4)
    assert fresh(o).status == "partial" and shelf(batch, w.georgetown) == (14, 4, 0, 10)
    with pytest.raises(RuleError, match="can't be cancelled"):
        orders.cancel_order(w.clerk, o, "x")
    orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 4))
    assert fresh(o).status == "full"
    with pytest.raises(RuleError, match="Fully dispatched"):
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 1))


def test_choosing_another_batch_frees_the_reserved_one(w):  # FR-057
    a = receive(w.staff, w.milk, w.supplier, w.georgetown, 10, code="a", expiry=date(2027, 6, 1)).batch
    b = receive(w.staff, w.milk, w.supplier, w.georgetown, 10, code="b").batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    assert balance(a, w.georgetown).reserved == 8
    d = orders.dispatch_order(w.clerk, o, pick(o, b, w.georgetown, 8))
    assert d.allocations.get().batch == b and shelf(a, w.georgetown) == (10, 0, 0, 10) and shelf(b, w.georgetown) == (2, 0, 0, 2)


def test_shortage_is_shown_and_the_available_part_can_go(w):  # FR-064
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 6))
    with pytest.raises(RuleError, match="1 short") as e, transaction.atomic():
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 6))
    assert e.value.data["shortage"] and not Dispatch.objects.exists() and shelf(batch, w.georgetown)[0] == 5
    orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 6), send_available=True)
    line = o.lines.get()
    assert (line.dispatched, line.outstanding) == (5, 1) and fresh(o).status == "partial"


def test_other_orders_reservations_cannot_be_sent(w):  # FR-049
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    assert o.lines.get().reserved == 2
    with pytest.raises(RuleError, match="3 short"), transaction.atomic():
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 5))


def test_no_more_than_ordered(w):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    with pytest.raises(RuleError, match="Only 5"), transaction.atomic():
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 6))


@pytest.mark.parametrize("field,label", [("expiry_date", "expiry date"), ("best_before_date", "best before date")])
def test_passed_dates_block_dispatch_and_flag_the_order(w, field, label):  # FR-061, FR-062, FR-063
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    spare = receive(w.staff, w.milk, w.supplier, w.georgetown, 10, code="B2", expiry=FAR + timedelta(1)).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    today = timezone.localdate()
    SupplierBatch.objects.filter(pk=batch.pk).update(**{field: today})
    assert fresh(batch).sendable  # the date itself is still allowed
    SupplierBatch.objects.filter(pk=batch.pk).update(**{field: today - timedelta(1)})
    with pytest.raises(RuleError, match=f"passed its {label}"), transaction.atomic():
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 5))
    assert o in orders.needing_reallocation()
    orders.reallocate(w.clerk, o)
    assert o not in orders.needing_reallocation() and balance(spare, w.georgetown).reserved == 5
    assert batch not in [b.batch for b in stock.eligible_balances(w.milk)]


def test_reducing_and_cancelling_release_stock(w):  # FR-051, FR-052
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    orders.change_quantity(w.clerk, o.lines.get(), D(3))
    assert shelf(batch, w.georgetown) == (10, 3, 0, 7)
    orders.change_quantity(w.clerk, o.lines.get(), D(12))
    assert o.lines.get().reserved == 10
    orders.cancel_order(w.clerk, o, "Customer closed")
    assert shelf(batch, w.georgetown) == (10, 0, 0, 10) and fresh(o).status == "cancelled"


def test_partial_order_closes_when_reduced_to_what_was_sent(w):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 3))
    with pytest.raises(RuleError):
        orders.change_quantity(w.clerk, o.lines.get(), D(2))
    orders.change_quantity(w.clerk, o.lines.get(), D(3))
    assert fresh(o).status == "full" and shelf(batch, w.georgetown) == (7, 0, 0, 7)


def test_returns_wait_for_a_manager(w):  # FR-054
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    a = orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 8)).allocations.get()
    ret = orders.record_return(w.staff, a, location=w.linden, quantity=D(3), reason="Refused")
    assert shelf(batch, w.linden) == (3, 0, 3, 0)
    with pytest.raises(RuleError, match="Up to 5"):
        orders.record_return(w.staff, a, location=w.linden, quantity=D(6), reason="Refused")
    stock.decide_restriction(w.manager, ret.restriction, action="release", quantity=D(3), reason="Good", evidence="Inspected")
    assert shelf(batch, w.linden) == (3, 0, 0, 3)


# ---------------------------------------------------------------- recalls and trace

def test_forty_blocked_attempts_and_forty_good_ones(w):  # NFR-S1, NFR-S2, NFR-S3
    bad = []
    for n in range(20):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 2, code=f"bad-{n}", expiry=date(2027, 1, 1) + timedelta(n)).batch
        bad.append((batch, order(w.clerk, w.customer, w.georgetown, (w.milk, 2))))
    for n, (batch, _) in enumerate(bad):
        case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Suspect")
        if n % 2:
            recalls.decide(w.manager, case, action="confirm", reason="Confirmed")
    before = StockMovement.objects.count()
    for n, (batch, o) in enumerate(bad):
        for flag in (False, True):  # an ordinary try and the "send what is available" button
            with pytest.raises(RuleError) as e, transaction.atomic():
                orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 1), send_available=flag)
            assert batch.code in e.value.message and ("Recalled" if n % 2 else "On hold") in e.value.message
    assert StockMovement.objects.count() == before and stock.eligible_balances(w.milk) == []
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 1), confirm=False)
    with pytest.raises(RuleError), transaction.atomic():
        orders.confirm_order(w.clerk, o)
    for n in range(40):
        good = receive(w.staff, w.milk, w.supplier, w.georgetown, 1, code=f"good-{n}").batch
        o = order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
        orders.dispatch_order(w.clerk, o, pick(o, good, w.georgetown, 1))
        assert fresh(o).status == "full"


def test_recall_decisions(w):  # FR-068, FR-071, FR-092
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Smell")
    for person in (w.staff, w.officer, w.admin, w.executive):
        with pytest.raises(PermissionDenied):
            recalls.decide(person, case, action="confirm", reason="x")
    with pytest.raises(RuleError, match="reason"):
        recalls.decide(w.manager, case, action="confirm", reason="")
    recalls.decide(w.manager, case, action="confirm", reason="Supplier notice")
    assert fresh(batch).status == "recalled"
    with pytest.raises(RuleError, match="reviewed"), transaction.atomic():
        recalls.decide(w.manager, case, action="reverse", reason="Wrong batch", evidence="Letter")
    recalls.decide(w.manager, case, action="reverse", reason="Wrong batch", evidence="Letter", reviewed=True)
    case = fresh(case)
    assert case.status == "reversed" and [d.action for d in case.decisions.all()] == ["confirm", "reverse"]
    assert case.raised_by == w.staff and shelf(batch, w.georgetown)[3] == 10


def test_batch_stays_held_while_any_case_is_open(w):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    a = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="One")
    recalls.flag_batch(w.clerk, batch, location=w.georgetown, reason="Two")
    recalls.decide(w.manager, a, action="release", reason="Fine", evidence="Lab")
    assert fresh(batch).status == "on_hold" and balance(batch, w.georgetown).on_hold


def test_failed_hold_is_pending_attention_but_still_blocks(w, monkeypatch):  # FR-070
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    receive(w.staff, w.milk, w.supplier, w.linden, 10)
    o = order(w.clerk, w.customer, w.linden, (w.milk, 2))
    real = recalls._hold_location

    def broken(b):
        if b.location == w.linden:
            raise DatabaseError("lock wait timeout")
        real(b)

    monkeypatch.setattr(recalls, "_hold_location", broken)
    case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Smell")
    assert case.status == "attention" and [h.location for h in case.failed_holds] == [w.linden]
    with pytest.raises(RuleError, match="On hold"), transaction.atomic():
        orders.dispatch_order(w.clerk, o, pick(o, batch, w.linden, 1))
    monkeypatch.setattr(recalls, "_hold_location", real)
    assert recalls.retry_holds(w.staff, case).status == "suspected"


def test_flag_needs_a_real_location_and_reason(w):  # FR-069
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    for location, reason in ((None, "x"), (w.georgetown, " "), (w.linden, "x")):
        with pytest.raises(RuleError):
            recalls.flag_batch(w.staff, batch, location=location, reason=reason)
    assert not RecallCase.objects.exists() and fresh(batch).status == "available"


def test_trace_separates_supplied_from_outstanding(w):  # FR-075, FR-076, FR-078, FR-080
    from recalls.trace import build

    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 20).batch
    content, missing = build(batch)
    assert content["supplied"] == [] and content["stock"][0]["on_hand"] == "20" and missing == []
    sent = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    orders.dispatch_order(w.clerk, sent, pick(sent, batch, w.georgetown, 5))
    waiting = order(w.clerk, w.customer, w.georgetown, (w.milk, 7))
    recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Smell")
    content, _ = build(fresh(batch))
    assert [(s["order"], s["quantity"]) for s in content["supplied"]] == [(sent.code, "5")]
    assert [(s["order"], s["reserved"], s["reallocate"]) for s in content["outstanding"]] == [(waiting.code, "7", True)]


def test_report_must_match_the_records_to_be_confirmed(w):  # FR-081, FR-085, NFR-S5
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 20).batch
    report = recalls.generate_report(w.officer, batch)
    recalls.add_note(w.officer, batch, "Called the supplier")
    receive(w.staff, w.milk, w.supplier, w.georgetown, 1)
    with pytest.raises(RuleError, match="records have changed"):
        recalls.confirm_report(w.officer, report)
    report = recalls.confirm_report(w.officer, recalls.generate_report(w.officer, batch))
    assert report.confirmed_by == w.officer and report.criteria["Batch"] == batch.code and report.content["notes"]
    recalls.archive(w.manager, report, "Duplicate")
    assert RecallReport.objects.filter(pk=report.pk).exists()


# ---------------------------------------------------------------- history

@pytest.mark.parametrize("table", ["core_auditentry", "stock_stockmovement", "orders_dispatch", "orders_dispatchallocation"])
@pytest.mark.parametrize("sql", ["UPDATE {t} SET id = id + 100000", "DELETE FROM {t}"])
def test_the_database_refuses_changes_to_history(w, table, sql):  # FR-031, FR-053, FR-096, NFR-SEC4
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, 5))
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as c:
        c.execute(sql.format(t=table))


def test_change_is_not_saved_without_its_history(w, monkeypatch):  # FR-094 form
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5).batch

    def fail(*a, **k):
        raise DatabaseError("history table unavailable")

    monkeypatch.setattr("stock.services.record", fail)
    with pytest.raises(DatabaseError), transaction.atomic():
        stock.send_transfer(w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(5))
    assert balance(batch, w.georgetown).on_hand == 5 and AuditEntry.objects.filter(action="transfer_sent").count() == 0


def test_fifteen_seeded_recalls_list_exactly_the_right_customers(w):  # recall accuracy target
    """Random sales, with the expected list kept separately by the test and compared with each report."""
    import random

    from catalog.models import Customer

    rng = random.Random(2101)
    buyers = [Customer.objects.create(name=f"Buyer {n}", phone="592-000", delivery_address="Fictional") for n in range(8)]
    batches = [receive(w.staff, w.milk, w.supplier, w.georgetown, 200, code=f"S{n:02d}").batch for n in range(15)]
    expected = {b.pk: {} for b in batches}
    for buyer in buyers:
        for batch in rng.sample(batches[:-1], 9):  # the last batch is never sold, so its list must be empty
            quantity = D(rng.randint(1, 12))
            o = order(w.clerk, buyer, w.georgetown, (w.milk, quantity))
            orders.dispatch_order(w.clerk, o, pick(o, batch, w.georgetown, quantity))
            expected[batch.pk][(str(buyer), o.code)] = str(quantity)
    assert expected[batches[-1].pk] == {} and sum(map(len, expected.values())) == 72
    for batch in batches:
        case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Seeded")
        recalls.decide(w.manager, case, action="confirm", reason="Seeded")
        content = recalls.generate_report(w.officer, batch).content
        assert {(s["customer"], s["order"]): s["quantity"] for s in content["supplied"]} == expected[batch.pk]
        assert content["stock"][0]["on_hand"] == str(200 - sum(map(int, expected[batch.pk].values())))
