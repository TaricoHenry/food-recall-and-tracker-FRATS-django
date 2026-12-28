"""Two people acting at the same moment, with real database connections."""

import threading
import uuid
from decimal import Decimal

import pytest
from django.db import connection
from django.test import Client
from django.urls import reverse

from orders import services as orders
from orders.models import CustomerOrder
from recalls.services import flag_batch
from stock import services as stock
from stock.models import StockTransfer, SupplierBatch
from tests.conftest import balance, build_world, order, receive

pytestmark = pytest.mark.usefixtures("committed")


def together(*jobs):
    """Run the jobs at the same time through the web pages, and return the status codes."""
    barrier, results = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, user, url, data):
        try:
            client = Client()
            client.force_login(user)
            barrier.wait()
            results[i] = client.post(url, {"token": str(uuid.uuid4()), **data}).status_code
        except Exception as exc:
            results[i] = repr(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i, *job)) for i, job in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    return results


def test_the_last_stock_is_reserved_once():  # FR-049
    w = build_world()
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    drafts = [order(w.clerk, w.customer, w.georgetown, (w.milk, 4), confirm=False) for _ in range(8)]
    codes = together(*[(w.clerk, reverse("order_confirm", args=[o.pk]), {}) for o in drafts])
    assert codes == [302] * 8
    assert balance(batch, w.georgetown).reserved == 10 and stock.reconcile() == []
    assert CustomerOrder.objects.filter(status="pending").count() == 3


def test_the_same_form_sent_five_times_at_once_counts_once():  # FR-040
    w = build_world()
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    token = str(uuid.uuid4())
    data = {"token": token, "source": w.georgetown.pk, "destination": w.linden.pk, "quantity": 5}
    codes = together(*[(w.staff, reverse("transfer_new", args=[batch.pk]), data)] * 5)
    assert codes == [302] * 5
    assert StockTransfer.objects.count() == 1 and balance(batch, w.georgetown).on_hand == 45


def test_transfers_cannot_overdraw():  # FR-039
    w = build_world()
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 10).batch
    data = {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": 4}
    codes = together(*[(w.staff, reverse("transfer_new", args=[batch.pk]), data)] * 6)
    assert sorted(codes) == [302, 302, 422, 422, 422, 422] and balance(batch, w.georgetown).on_hand == 2


def test_flag_against_dispatch_never_leaves_a_gap():  # FR-058, FR-066
    """Whichever gets the lock first wins; nothing may leave after the hold is recorded."""
    w = build_world()
    for n in range(6):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code=f"r{n}").batch
        o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
        line = o.lines.get()
        codes = together(
            (w.clerk, reverse("dispatch_new", args=[o.pk]), {f"q-{line.pk}-{batch.pk}-{w.georgetown.pk}": 5}),
            (w.staff, reverse("flag", args=[batch.pk]), {"location": w.georgetown.pk, "reason": "Smell"}))
        assert codes[1] == 302 and codes[0] in (302, 422)
        batch.refresh_from_db()
        assert batch.status == "on_hold" and balance(batch, w.georgetown).on_hand == (0 if codes[0] == 302 else 5)
    assert stock.reconcile() == []


def test_mixed_work_on_one_batch_neither_deadlocks_nor_drifts():
    w = build_world()
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 100).batch
    receive(w.staff, w.milk, w.supplier, w.linden, 100)
    drafts = [order(w.clerk, w.customer, w.georgetown, (w.milk, 9), confirm=False) for _ in range(4)]
    placed = [order(w.clerk, w.customer, w.georgetown, (w.milk, 7)) for _ in range(4)]
    jobs = [(w.clerk, reverse("order_confirm", args=[o.pk]), {}) for o in drafts]
    jobs += [(w.clerk, reverse("dispatch_new", args=[o.pk]), {f"q-{o.lines.get().pk}-{batch.pk}-{w.georgetown.pk}": 7}) for o in placed]
    jobs += [(w.staff, reverse("transfer_new", args=[batch.pk]), {"source": w.linden.pk, "destination": w.georgetown.pk, "quantity": 3})] * 3
    jobs += [(w.staff, reverse("withhold", args=[batch.pk]), {
        "location": w.georgetown.pk, "kind": "damaged", "quantity": 30, "reason": "Wet"})] * 2
    codes = together(*jobs)
    assert set(codes) <= {302, 422}, codes
    assert stock.reconcile() == []
