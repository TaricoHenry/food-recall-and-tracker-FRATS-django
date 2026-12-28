"""The five test cases from the System Testing document, with their own data and expected results.

They go through the real pages. Each case has separate data because the document reuses some identifiers.
"""

import io
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from pypdf import PdfReader

from accounts.models import User
from catalog.models import Customer, Location, Product, Supplier
from orders import services as orders
from orders.models import CustomerOrder, Dispatch, DispatchAllocation, OrderLine, StockReservation
from recalls.models import RecallCase, RecallReport
from stock import services as stock
from stock.models import StockBalance, SupplierBatch
from tests.conftest import balance, make_user

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def end_of_december(monkeypatch):
    """The documents use dates in December 2026; keep the tests valid whenever they run."""
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a, **k: date(2026, 12, 21))


def place(name):
    return Location.objects.get_or_create(name=name)[0]


def supplier(number, name):
    return Supplier.objects.create(pk=number, code=f"SUP-{number:03d}", name=name)


def product(number, name, unit):
    return Product.objects.create(sku=f"PROD-{number:03d}", name=name, unit=unit)


def customer(number, name):
    return Customer.objects.create(pk=number, code=f"CUST-{number:03d}", name=name, phone="592-000-0000", delivery_address="Fictional")


def batch_of(number, sup, prod, code=None, expiry=date(2027, 12, 31)):
    """Create the batch first so it has the number the document uses."""
    return SupplierBatch.objects.create(
        pk=number, code=f"BATCH-{number:03d}", supplier=sup, product=prod, supplier_code=code or f"CODE-{number:03d}", expiry_date=expiry)


def deliver(user, batch, location, quantity, ref, on):
    return stock.receive(user, supplier=batch.supplier, product=batch.product, supplier_code=batch.supplier_code, location=location,
                         quantity=D(quantity), unit=batch.product.unit, received_on=on, delivery_reference=ref, expiry_date=batch.expiry_date)


# ------------------------------------------------ Test case 1: FR015-TC01

@pytest.fixture
def case1():
    staff = make_user("STAFF-001", "warehouse")
    s6, s7 = supplier(6, "Harbour View Foods"), supplier(7, "Savannah Trade Supplies")
    rows = {
        "A": (9, s6, product(8, "Wheat Flour", "bags"), "FL-2611", date(2027, 11, 30), "DEL-001", 40, 1, "Georgetown"),
        "B": (10, s6, product(9, "Canned Tuna", "cases"), "TU-2611", date(2028, 6, 30), "DEL-003", 30, 2, "Linden"),
        "C": (11, s7, product(10, "Pasta", "cartons"), "PA-2611", date(2027, 10, 31), "DEL-005", 50, 3, "Georgetown"),
        "D": (12, s6, product(11, "Peanut Butter", "cases"), "PB-2611", date(2027, 8, 31), "DEL-008", 24, 4, "Linden"),
    }
    out = {"staff": staff, "s7": s7}
    for label, (n, s, p, code, expiry, ref, qty, day, where) in rows.items():
        out[label] = batch_of(n, s, p, code, expiry)
        deliver(staff, out[label], place(where), qty, ref, date(2026, 12, day))
    return out


@pytest.mark.parametrize("label,sup,deliveries,receipts,stock_at", [
    ("A", None, [("DEL-002", 25, 14, "Georgetown")], ["DEL-001", "DEL-002"], {"Georgetown": 65}),
    ("B", None, [("DEL-004", 18, 15, "New Amsterdam")], ["DEL-003", "DEL-004"], {"Linden": 30, "New Amsterdam": 18}),
    ("C", None, [("DEL-006", 20, 16, "Georgetown"), ("DEL-007", 20, 16, "Georgetown")], ["DEL-005", "DEL-006", "DEL-007"], {"Georgetown": 90}),
    ("D", "s7", [("DEL-009", 16, 17, "Linden")], ["DEL-008"], {"Linden": 24}),
])
def test_case_1_repeat_delivery(case1, post, client, label, sup, deliveries, receipts, stock_at):
    batch = case1[label]
    first = batch.receipts.values().get()
    for ref, quantity, day, where in deliveries:
        response = post(case1["staff"], reverse("receipt_new"), {
            "supplier": (case1[sup] if sup else batch.supplier).pk, "product": batch.product_id, "supplier_code": batch.supplier_code,
            "quantity": quantity, "unit": batch.product.unit, "received_on": f"2026-12-{day}", "expiry_date": batch.expiry_date,
            "delivery_reference": ref, "location": place(where).pk})
        assert response.status_code == 302, response.context["form"].errors
    found = client.get(reverse("batches"), {"q": batch.supplier_code}).context["page"].object_list
    assert len(found) == (2 if label == "D" else 1)
    assert sorted(batch.receipts.values_list("delivery_reference", flat=True)) == receipts
    assert {b.location.name: b.on_hand for b in batch.balances.all()} == stock_at
    assert batch.receipts.values().order_by("id").first() == first  # the first receipt did not change
    if label == "D":
        new = SupplierBatch.objects.get(supplier=case1["s7"], supplier_code="PB-2611")
        assert new.pk != batch.pk and list(new.receipts.values_list("delivery_reference", "quantity")) == [("DEL-009", D(16))]
        assert sum(b.on_hand for b in StockBalance.objects.filter(batch__product=batch.product)) == 40
    assert stock.reconcile() == []


# ------------------------------------------------ Test case 2: FR038-TC02

def test_case_2_balances_follow_movements(post, client):
    staff, manager = make_user("warehouse", "warehouse"), make_user("MGR-002", "manager")
    gt, berbice = place("Georgetown"), place("Berbice")
    batch = batch_of(4, supplier(1, "Feel Good Farms Ltd"), product(1, "Frozen chicken breast", "units"))
    deliver(staff, batch, gt, 50, "DEL-1", date(2026, 12, 1))

    def figures():
        c = client.get(batch.get_absolute_url()).context
        at = {b.location.name: b.on_hand for b in c["balances"]}
        return at.get("Georgetown", 0), at.get("Berbice", 0), c["transit"], c["total"]

    client.force_login(staff)
    assert figures() == (50, 0, 0, 50)  # TEST A

    def send(quantity, confirm):
        assert post(staff, reverse("transfer_new", args=[4]), {
            "source": gt.pk, "destination": berbice.pk, "quantity": quantity}).status_code == 302
        transfer = batch.transfers.first()
        assert figures()[2] == quantity
        post(staff, reverse("transfer_receive", args=[transfer.pk]), {"quantity": confirm, "damaged": 0})
        transfer.refresh_from_db()
        return transfer

    assert send(20, 20).status == "completed"
    assert figures() == (30, 20, 0, 50)  # TEST B, first run
    short = send(10, 7)
    assert figures() == (20, 27, 3, 50)  # TEST B, second run
    assert (short.status, short.received, short.in_transit) == ("discrepancy", 7, 3)
    assert client.get(reverse("reconciliation")).context["problems"] == []

    StockBalance.objects.filter(batch=batch, location=gt).update(on_hand=21)  # TEST C: a figure no movement explains
    problems = client.get(reverse("reconciliation")).context["problems"]
    assert [(p["location"].name, p["balance"].on_hand, p["on_hand"]) for p in problems] == [("Georgetown", 21, 20)]
    StockBalance.objects.filter(batch=batch, location=gt).update(on_hand=20)

    assert post(staff, reverse("transfer_resolve", args=[short.pk]), {"resolution": "lost", "reason": "x"}).status_code == 403
    assert post(manager, reverse("transfer_resolve", args=[short.pk]), {"resolution": "returned", "reason": "Found on the truck"}).status_code == 302
    assert figures() == (23, 27, 0, 50)


# ------------------------------------------------ Test case 3: TC-FR065-001

def test_case_3_staff_flag_a_batch(post, client):
    staff, clerk = make_user("STAFF-001", "warehouse"), make_user("clerk", "dispatch")
    gt, linden = place("Georgetown Warehouse"), place("Linden")
    s = supplier(4, "East Coast Supplies")
    oil, rice = batch_of(1, s, product(4, "Cooking Oil", "cases")), batch_of(2, s, product(3, "Rice", "bags"))
    for b in (oil, rice):
        deliver(staff, b, gt, 20, f"D-{b.pk}", date(2026, 12, 1))
        deliver(staff, b, linden, 10, f"E-{b.pk}", date(2026, 12, 1))
    buyer = customer(1, "Palm Court")
    oil_order = orders.confirm_order(clerk, orders.save_draft(clerk, None, customer=buyer, location=gt, requested_date=date(2027, 1, 5), lines=[(oil.product, D(5))]))

    # Data set A
    reason = "Damage in packaging during stock inspection was reported."
    response = post(staff, reverse("flag", args=[1]), {"location": gt.pk, "reason": reason})
    case = RecallCase.objects.get()
    assert response.status_code == 302 and response.url == case.get_absolute_url()
    assert (case.batch_id, case.location, case.reason, case.raised_by, case.status) == (1, gt, reason, staff, "suspected")
    oil.refresh_from_db()
    assert oil.status == "on_hold"
    page = client.get(oil.get_absolute_url())
    assert [b.status_label for b in page.context["balances"]] == ["On hold", "On hold"]
    assert all(b.available == 0 for b in page.context["balances"])
    line = oil_order.lines.get()
    refused = post(clerk, reverse("dispatch_new", args=[oil_order.pk]), {f"q-{line.pk}-1-{gt.pk}": 5})
    assert refused.status_code == 422 and "BATCH-001" in refused.context["error"] and "On hold" in refused.context["error"]
    assert not Dispatch.objects.exists()

    # Data set B: location missing
    response = post(staff, reverse("flag", args=[2]), {"location": "", "reason": "Suspected contamination reported during stock inspection."})
    assert response.status_code == 422
    assert "Choose the location" in response.content.decode()
    rice.refresh_from_db()
    assert RecallCase.objects.count() == 1 and rice.status == "available" and rice.sendable


# ------------------------------------------------ Test case 4: FR-048-TC01

@pytest.fixture
def case4():
    clerk = make_user("clerk", "dispatch")
    staff = make_user("staff", "warehouse")
    s4, s5 = supplier(4, "East Coast Supplies"), supplier(5, "Valley Wholesale Supplies")
    gt, na, linden = place("Georgetown"), place("New Amsterdam"), place("Linden")
    beef = product(6, "Corned Beef", "cases")
    stock_rows = [
        (batch_of(4, s4, product(4, "Cooking Oil", "cases")), gt, 6), (batch_of(5, s4, product(5, "White Sugar", "bags")), na, 40),
        (batch_of(6, s4, beef), linden, 30), (batch_of(7, s4, beef), linden, 40),
        (batch_of(8, s5, product(7, "Evaporated Milk", "cases")), gt, 20)]
    for b, where, quantity in stock_rows:
        deliver(staff, b, where, quantity, f"D-{b.pk}", date(2026, 12, 1))
    from recalls.services import flag_batch
    flag_batch(staff, SupplierBatch.objects.get(pk=7), location=linden, reason="Dented tins")
    palm = customer(10, "Palm Court")
    CustomerOrder.objects.create(pk=6, code="ORD-006", customer=palm, location=gt, requested_date=date(2027, 1, 5), created_by=clerk)
    held = CustomerOrder.objects.get(pk=6)
    orders.save_draft(clerk, held, customer=palm, location=gt, requested_date=date(2027, 1, 5),
                      lines=[(Product.objects.get(sku="PROD-007"), D(12))])
    orders.confirm_order(clerk, held)
    return clerk


@pytest.mark.parametrize("label,cust,name,sku,where,quantity,reserved,unallocated,on_hand,available,back_to", [
    ("A", 6, "Sunshine Grocery", "PROD-004", "Georgetown", 10, 6, 4, 6, 0, 6),
    ("B", 7, "Steamy Restaurant", "PROD-005", "New Amsterdam", 25, 25, 0, 40, 15, 40),
    ("C", 8, "Rockstone Mart", "PROD-006", "Linden", 50, 30, 20, 70, 0, 30),
    ("D", 9, "Riverside Supermarket", "PROD-007", "Georgetown", 15, 8, 7, 20, 0, 8),
])
def test_case_4_short_stock(case4, post, client, label, cust, name, sku, where, quantity, reserved, unallocated, on_hand, available, back_to):
    location, item = place(where), Product.objects.get(sku=sku)

    def shelf():
        rows = StockBalance.objects.filter(batch__product=item, location=location).select_related("batch")
        return sum(r.on_hand for r in rows), sum(r.available for r in rows)

    assert shelf() == (on_hand, back_to)
    response = post(case4, reverse("order_new"), {
        "customer": customer(cust, name).pk, "location": location.pk, "requested_date": "2027-06-12",
        "product": [item.pk], "quantity": [quantity], "then": "confirm"})
    assert response.status_code == 302
    made = CustomerOrder.objects.exclude(pk=6).get()
    line = client.get(made.get_absolute_url()).context["lines"][0]
    assert (line.quantity, line.reserved, line.unallocated) == (quantity, reserved, unallocated)
    assert made.get_status_display() == "Pending"
    assert shelf() == (on_hand, available)
    assert not StockReservation.objects.filter(batch_id=7).exists()
    assert OrderLine.objects.get(order_id=6).reserved == 12
    assert not Dispatch.objects.exists()

    post(case4, reverse("order_cancel", args=[made.pk]), {"reason": "Test finished"})
    made.refresh_from_db()
    assert made.get_status_display() == "Cancelled" and shelf() == (on_hand, back_to)
    assert SupplierBatch.objects.get(pk=7).get_status_display() == "On hold"
    assert stock.reconcile() == []


# ------------------------------------------------ Test case 5: FR079-TC01

@pytest.fixture
def case5():
    manager, officer = make_user("manager", "manager"), make_user("officer", "recall")
    out = {"officer": officer}
    rows = [
        (1, "Fresh Farms Ltd.", "Frozen Chicken", 1, "Georgetown", "Linden", 200, 50, [(1, "ABC Supermarket", 30), (2, "XYZ Store", 20)]),
        (2, "Farm Fresh Supplies", "Canned Beans", 2, "Georgetown", "New Amsterdam", 160, 40, [(4, "Market Plus", 25), (5, "Daily Needs Store", 15)]),
    ]
    for n, sup, prod, number, source, dest, received, moved, sales in rows:
        batch = batch_of(number, supplier(n, sup), product(n, prod, "units"))
        src, dst = place(source), place(dest)
        deliver(manager, batch, src, received, f"DEL-{n}", date(2026, 12, 1))
        t = stock.send_transfer(manager, batch, source=src, destination=dst, quantity=D(moved))
        stock.receive_transfer(manager, t, quantity=D(moved))
        for c, name, quantity in sales:
            CustomerOrder.objects.create(pk=c, code=f"ORD-{c:03d}", customer=customer(c, name), location=src,
                                         requested_date=date(2026, 12, 20), created_by=manager)
            o = orders.save_draft(manager, CustomerOrder.objects.get(pk=c), customer=Customer.objects.get(pk=c), location=src,
                                  requested_date=date(2026, 12, 20), lines=[(batch.product, D(quantity))])
            orders.confirm_order(manager, o)
            orders.dispatch_order(manager, o, [(o.lines.get().pk, batch.pk, src, D(quantity))])
        out[number] = batch
    # Only Linden is held for batch 1; batch 2 is held everywhere.
    stock.withhold(manager, out[1], location=place("Linden"), kind="hold", quantity=D(50), reason="Freezer alarm")
    from recalls.services import flag_batch
    flag_batch(manager, out[2], location=place("Georgetown"), reason="Bulging tins")

    # Batch 3 is loaded straight into the tables: stock and a sale with no movement history.
    rice = batch_of(3, supplier(3, "Green Valley Suppliers"), product(3, "Rice", "units"))
    for where, quantity in (("Georgetown", 60), ("Linden", 30)):
        StockBalance.objects.create(batch=rice, location=place(where), on_hand=quantity)
    sale = CustomerOrder.objects.create(pk=3, code="ORD-003", customer=customer(3, "City Grocery"), location=place("Georgetown"),
                                        requested_date=date(2026, 12, 20), created_by=manager, status="full")
    line = OrderLine.objects.create(order=sale, product=rice.product, quantity=15, dispatched=15)
    from django.utils import timezone
    d = Dispatch.objects.create(order=sale, dispatched_at=timezone.now(), dispatched_by=manager)
    DispatchAllocation.objects.create(dispatch=d, line=line, batch=rice, location=place("Georgetown"), quantity=15)
    out[3] = rice
    return out


def generate(post, client, officer, batch):
    response = post(officer, reverse("report_generate", args=[batch.pk]))
    assert response.status_code == 302
    return RecallReport.objects.get(batch=batch), client.get(response.url).content.decode()


@pytest.mark.parametrize("number,texts,stock_rows,transfer,sales", [
    (1, ["Fresh Farms Ltd.", "Frozen Chicken", "BATCH-001"], [("Georgetown", "100", "Available"), ("Linden", "50", "On hold")], ("50", "Georgetown", "Linden"),
     [("ABC Supermarket", "ORD-001", "30"), ("XYZ Store", "ORD-002", "20")]),
    (2, ["Farm Fresh Supplies", "Canned Beans", "BATCH-002"], [("Georgetown", "80", "On hold"), ("New Amsterdam", "40", "On hold")], ("40", "Georgetown", "New Amsterdam"),
     [("Market Plus", "ORD-004", "25"), ("Daily Needs Store", "ORD-005", "15")]),
])
def test_case_5_complete_reports(case5, post, client, number, texts, stock_rows, transfer, sales):
    report, html = generate(post, client, case5["officer"], case5[number])
    c = report.content
    assert report.missing == [] and report.completeness == "Complete"
    assert all(t in html for t in texts)
    assert [(s["location"], s["on_hand"], s["status"]) for s in c["stock"]] == stock_rows
    assert transfer in [(m["quantity"], m["origin"], m["destination"]) for m in c["movements"] if m["type"] == "Transfer received"]
    assert [(s["customer"].split(" ", 1)[1], s["order"], s["quantity"]) for s in c["supplied"]] == sales


def test_case_5_missing_movements_are_reported(case5, post, client):
    report, html = generate(post, client, case5["officer"], case5[3])
    assert report.completeness == "Incomplete" and report.content["movements"] == []
    assert any(m.startswith("Movement history") for m in report.missing)
    assert "This report is incomplete" in html and "City Grocery" in html and "ORD-003" in html
    assert [(s["location"], s["on_hand"], s["status"]) for s in report.content["stock"]] == [
        ("Georgetown", "60", "Available"), ("Linden", "30", "Available")]


def test_case_5_pdf_export(case5, post, client, monkeypatch):
    report, _ = generate(post, client, case5["officer"], case5[1])
    before = list(StockBalance.objects.values()), list(CustomerOrder.objects.values())
    response = client.get(reverse("report_pdf", args=[report.pk]))
    assert response["Content-Type"] == "application/pdf"
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages).split())
    for expected in ("Fresh Farms Ltd.", "Frozen Chicken", "BATCH-001", "ABC Supermarket", "XYZ Store", "ORD-001", "ORD-002", "Transfer received"):
        assert expected in text
    assert before == (list(StockBalance.objects.values()), list(CustomerOrder.objects.values()))

    monkeypatch.setattr("recalls.views.render_pdf", lambda *a: 1 / 0)
    failed = client.get(reverse("report_pdf", args=[report.pk]), headers={"X-Requested-With": "fetch"})
    assert failed.status_code == 500 and "couldn't be created" in failed.json()["error"]
