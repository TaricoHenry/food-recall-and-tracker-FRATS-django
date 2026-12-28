"""Loads fictional demonstration data through the same rules the pages use."""

from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal as D

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from catalog.models import Customer, Location, Product, Supplier
from core.audit import record, snapshot
from orders import services as orders
from recalls import services as recalls
from stock import services as stock

PEOPLE = [
    ("warehouse", "Anil Persaud", "warehouse", []), ("linden", "Shonette Adams", "warehouse", ["Linden"]),
    ("dispatch", "Marlon Baptiste", "dispatch", []), ("recall", "Dr. Joy Fernandes", "recall", []),
    ("manager", "Eldon Marks", "manager", []), ("admin", "Priya Singh", "admin", []),
    ("executive", "Roy Van Sluytman", "executive", []), ("auditor", "Carol Benn", "auditor", []),
]


@contextmanager
def clock(days_ago, hour=9, minute=0):
    """Record something as if it happened earlier, so the demo history has realistic dates."""
    real = timezone.now
    local = timezone.localtime(real()) - timedelta(days=days_ago)
    moment = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    moment = min(moment, real())
    timezone.now = lambda: moment
    try:
        yield moment.date()
    finally:
        timezone.now = real


class Command(BaseCommand):
    help = "Load fictional demo data into an empty database"

    @transaction.atomic
    def handle(self, **options):
        if User.objects.exists():
            raise CommandError("The database already has users. Demo data only loads into an empty database.")
        if not settings.DEMO_PASSWORD:
            raise CommandError("Set DEMO_PASSWORD in .env first (run ./setup.sh).")
        self.people = {}
        with clock(40):
            places = {n: Location.objects.create(name=n, address=a) for n, a in [
                ("Georgetown", "Lot 12 Fictional Road, Georgetown"), ("Linden", "4 Example Avenue, Linden"),
                ("New Amsterdam", "9 Sample Street, New Amsterdam")]}
            for username, name, role, at in PEOPLE:
                user = User.objects.create_user(username, password=settings.DEMO_PASSWORD, full_name=name, role=role)
                user.locations.set([places[x] for x in at])
                self.people[username] = user
            suppliers = [Supplier.objects.create(name=n, contact_name=c, phone=p) for n, c, p in [
                ("Fresh Farms Ltd.", "Dale Moore", "592-555-0101"), ("Harbour View Foods", "Lisa Chan", "592-555-0102"),
                ("Savannah Trade Supplies", "Omar Khan", "592-555-0103"), ("East Coast Supplies", "Tessa Roberts", "592-555-0104")]]
            products = {k: Product.objects.create(sku=k, name=n, unit=u, storage_notes=s, expiry_required=e) for k, n, u, s, e in [
                ("CHK-10", "Frozen Chicken 10 kg", "cases", "Keep frozen at -18 °C", True),
                ("TUN-24", "Canned Tuna 24 pack", "cases", "Dry store", True), ("FLR-25", "Wheat Flour 25 kg", "bags", "Dry store, off the floor", True),
                ("MLK-48", "Evaporated Milk 48 pack", "cases", "Dry store", True), ("OIL-12", "Cooking Oil 12 x 1 L", "cases", "Away from sunlight", True),
                ("SLT-20", "Table Salt 20 kg", "bags", "Keep dry", False), ("CHS-05", "Cheddar Cheese 5 kg", "blocks", "Chill at 4 °C", True)]}
            customers = [Customer.objects.create(name=n, contact_name=c, phone=p, delivery_address=a) for n, c, p, a in [
                ("ABC Supermarket", "Nadia Ali", "592-555-0201", "21 Fictional Street, Georgetown"),
                ("Riverside Supermarket", "Paul Grant", "592-555-0202", "3 River Example, Linden"),
                ("Sunshine Grocery", "Mei Wong", "592-555-0203", "88 Sample Row, Georgetown"),
                ("Palm Court Restaurant", "Ravi Das", "592-555-0204", "5 Demo Lane, Georgetown"),
                ("Market Plus", "Kim Charles", "592-555-0205", "14 Test Avenue, New Amsterdam")]]
            for obj in [*places.values(), *suppliers, *products.values(), *customers]:
                record(self.people["admin"], f"{obj._meta.model_name}_created", obj, changes=snapshot(obj))
        gt, linden, na = places.values()
        farm, harbour, savannah, coast = suppliers
        abc, riverside, sunshine, palm, market = customers
        staff, clerk, officer, manager = (self.people[x] for x in ("warehouse", "dispatch", "recall", "manager"))
        today = timezone.localdate()
        number = iter(range(1041, 2000))

        def receive(days, supplier, sku, code, place, quantity, expires=None, expected=None, best=None):
            with clock(days, 8, 30) as day:
                return stock.receive(
                    staff, supplier=supplier, product=products[sku], supplier_code=code, location=place, quantity=D(quantity),
                    unit=products[sku].unit, received_on=day, delivery_reference=f"DEL-{next(number)}",
                    expiry_date=today + timedelta(expires) if expires is not None else None,
                    best_before_date=today + timedelta(best) if best is not None else None,
                    expected_quantity=D(expected) if expected else None).batch

        def move(days, batch, source, destination, quantity, got=None):
            with clock(days, 11):
                transfer = stock.send_transfer(staff, batch, source=source, destination=destination, quantity=D(quantity))
            if got is not None:
                with clock(days - 1, 10):
                    stock.receive_transfer(staff, transfer, quantity=D(got))
            return transfer

        def sell(days, customer, place, lines, send=None):
            """`send` maps SKU to the quantity that left; None leaves the order waiting."""
            with clock(days, 13):
                order = orders.save_draft(clerk, None, customer=customer, location=place, requested_date=timezone.localdate() + timedelta(4),
                                          lines=[(products[k], D(q)) for k, q in lines.items()])
                orders.confirm_order(clerk, order)
            if send:
                with clock(days - 1, 15):
                    picks = []
                    for line in order.lines.all():
                        left = D(send.get(line.product.sku, 0))
                        for r in line.reservations.filter(quantity__gt=0):
                            take = min(left, r.quantity)
                            picks.append((line.pk, r.batch_id, r.location, take))
                            left -= take
                    orders.dispatch_order(clerk, order, picks)
            return order

        # The batch to demonstrate a recall with: three customers supplied, one order still waiting, stock in two places.
        chicken = receive(24, farm, "CHK-10", "00742", gt, 200, 210)
        receive(19, farm, "CHK-10", "00742", gt, 60, 210, expected=64)
        move(18, chicken, gt, linden, 50, 50)
        sell(16, abc, gt, {"CHK-10": 30}, {"CHK-10": 30})
        sell(14, sunshine, gt, {"CHK-10": 25}, {"CHK-10": 25})
        sell(10, riverside, linden, {"CHK-10": 20}, {"CHK-10": 12})
        sell(3, palm, gt, {"CHK-10": 18})

        # A confirmed recall.
        tuna = receive(30, harbour, "TUN-24", "TU-2611", gt, 90, 500)
        move(26, tuna, gt, na, 40, 40)
        sold = sell(21, market, na, {"TUN-24": 25}, {"TUN-24": 25})
        with clock(6, 9, 15):
            case = recalls.flag_batch(staff, tuna, location=gt, reason="Two tins found swollen during a stock check")
        with clock(6, 14):
            recalls.decide(manager, case, action="confirm", reason="Supplier confirmed a sealing fault on this batch", evidence="Supplier letter HV-118")
            recalls.add_note(officer, tuna, "Market Plus called. They have set the remaining cases aside for collection.")
        with clock(4, 10):
            orders.record_return(staff, sold.dispatches.get().allocations.get(), location=na, quantity=D(9), reason="Collected under the recall")
        receive(8, harbour, "TUN-24", "TU-2702", gt, 120, 560)

        # A suspected issue that a manager still has to decide.
        oil = receive(15, coast, "OIL-12", "CO-8841", gt, 80, 300)
        move(12, oil, gt, linden, 20, 20)
        sell(5, sunshine, gt, {"OIL-12": 15})
        with clock(1, 16):
            recalls.flag_batch(self.people["linden"], oil, location=linden, reason="Caps leaking on several bottles")

        # Everyday work left open: a short transfer, one on the road, a count to approve, a missing date, damage, dates running out.
        flour = receive(20, savannah, "FLR-25", "FL-2611", gt, 150, 320)
        move(7, flour, gt, na, 40, 37)
        move(1, flour, gt, linden, 25)
        sell(6, abc, gt, {"FLR-25": 40})
        receive(2, savannah, "FLR-25", "FL-2612", linden, 60)
        salt = receive(25, coast, "SLT-20", "S-19", gt, 45)
        receive(9, coast, "SLT-20", "S-20", gt, 45)
        with clock(1, 12):
            stock.request_adjustment(staff, salt, location=gt, change=D(-3), reason="Three bags short at the weekly count")
        milk = receive(28, harbour, "MLK-48", "EM-771", gt, 60, 18)
        receive(12, harbour, "MLK-48", "EM-802", gt, 100, 240)
        with clock(2, 9):
            stock.withhold(staff, milk, location=gt, kind="damaged", quantity=D(6), reason="Pallet dropped by the forklift")
        sell(4, market, gt, {"MLK-48": 70, "SLT-20": 12})
        cheese = receive(22, farm, "CHS-05", "CH-55", gt, 30, 1, best=1)
        sell(2, palm, gt, {"CHS-05": 8})
        # The cheese passed its best before date yesterday, so the order above needs other stock.
        with clock(0, 8):
            stock.correct_dates(manager, cheese, expiry_date=today + timedelta(6), best_before_date=today - timedelta(1),
                                reason="Best before date misread at receiving")
        receive(1, farm, "CHS-05", "CH-61", gt, 24, 60, best=45)
        problems = stock.reconcile()
        if problems:
            raise CommandError(f"Demo data does not reconcile: {problems}")
        self.stdout.write(self.style.SUCCESS(
            f"Demo data loaded. Log in as {', '.join(p[0] for p in PEOPLE)} with the DEMO_PASSWORD from .env."))
