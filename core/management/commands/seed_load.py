"""Adds many fictional batches, orders and dispatches for speed tests. Only runs on the throwaway database."""

import random
from datetime import timedelta
from decimal import Decimal as D

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import User
from catalog.models import Customer, Location, Product, Supplier
from orders.models import CustomerOrder, Dispatch, DispatchAllocation, OrderLine
from stock.models import BatchReceipt, StockBalance, StockMovement, SupplierBatch
from stock.services import reconcile

BIG = (500, 250, 100)  # batches sent out this many times, for the PDF sizes in NFR-P3


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("batches", type=int)

    @transaction.atomic
    def handle(self, batches, **options):
        if not connection.settings_dict["NAME"].startswith("test_"):
            raise CommandError("Load data only goes into the throwaway test database.")
        rng, now, today = random.Random(7), timezone.now(), timezone.localdate()
        user, places = User.objects.get(username="warehouse"), list(Location.objects.all())

        def many(model, prefix, n, **fields):
            start = (model.objects.order_by("-pk").values_list("pk", flat=True).first() or 0) + 1
            rows = [model(pk=start + i, code=f"{prefix}-{start + i:03d}", **{k: f(i) for k, f in fields.items()}) for i in range(n)]
            return model.objects.bulk_create(rows, 1000)

        suppliers = many(Supplier, "SUP", 40, name=lambda i: f"Load Supplier {i}")
        customers = many(Customer, "CUST", 300, name=lambda i: f"Load Customer {i}", phone=lambda i: "592-555-9999",
                         delivery_address=lambda i: "Fictional")
        Product.objects.bulk_create([Product(sku=f"LD-{i:04d}", name=f"Load Product {i}", unit="cases") for i in range(200)])
        products = list(Product.objects.filter(sku__startswith="LD-"))
        where = [places[i % len(places)] for i in range(batches)]
        sales = [BIG[i] if i < len(BIG) else rng.randint(0, 6) for i in range(batches)]
        made = many(SupplierBatch, "BATCH", batches, supplier=lambda i: suppliers[i % 40], product=lambda i: products[i % 200],
                    supplier_code=lambda i: f"LOAD-{BIG[i]}" if i < len(BIG) else f"L{i:05d}", first_received_on=lambda i: today - timedelta(rng.randint(1, 90)),
                    expiry_date=lambda i: today + timedelta(rng.randint(60, 700)))
        receipts = many(BatchReceipt, "REC", batches, batch=lambda i: made[i], location=lambda i: where[i], quantity=lambda i: D(1000),
                        unit=lambda i: "cases", received_on=lambda i: made[i].first_received_on,
                        delivery_reference=lambda i: f"LD-{i}", recorded_by=lambda i: user)
        StockMovement.objects.bulk_create([StockMovement(
            batch=b, type="receipt", quantity=1000, destination=where[i], user=user, reference=f"LD-{i}", receipt=receipts[i],
            at=now - timedelta(days=30)) for i, b in enumerate(made)], 1000)
        StockBalance.objects.bulk_create([
            StockBalance(batch=b, location=where[i], on_hand=1000 - sales[i]) for i, b in enumerate(made)], 1000)
        sold = [i for i, n in enumerate(sales) for _ in range(n)]
        orders = many(CustomerOrder, "ORD", len(sold), customer=lambda i: customers[i % 300], location=lambda i: where[sold[i]],
                      requested_date=lambda i: today - timedelta(rng.randint(1, 60)), status=lambda i: "full", created_by=lambda i: user)
        OrderLine.objects.bulk_create([OrderLine(order=o, product=made[sold[i]].product, quantity=1, dispatched=1)
                                       for i, o in enumerate(orders)], 1000)
        lines = {x.order_id: x for x in OrderLine.objects.filter(order__in=[o.pk for o in orders])}
        sent = many(Dispatch, "DSP", len(sold), order=lambda i: orders[i], dispatched_at=lambda i: now - timedelta(days=rng.randint(1, 29)),
                    dispatched_by=lambda i: user)
        DispatchAllocation.objects.bulk_create([DispatchAllocation(
            dispatch=d, line=lines[orders[i].pk], batch=made[sold[i]], location=where[sold[i]], quantity=1) for i, d in enumerate(sent)], 1000)
        by_dispatch = {a.dispatch_id: a for a in DispatchAllocation.objects.filter(dispatch__in=[d.pk for d in sent])}
        StockMovement.objects.bulk_create([StockMovement(
            batch=made[sold[i]], type="dispatch", quantity=1, origin=where[sold[i]], user=user, reference=d.code,
            allocation=by_dispatch[d.pk], at=d.dispatched_at) for i, d in enumerate(sent)], 1000)
        assert reconcile() == []
        self.stdout.write(f"{batches} batches, {len(sold)} orders and dispatches, {StockMovement.objects.count()} movements.")
