"""Every use case in the SRS (UC-01 to UC-09) and the design document (use cases 1 to 7), main flow and each alternative, through the pages."""

import io
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction
from django.urls import reverse
from pypdf import PdfReader

from catalog.models import Product, Supplier
from core.models import AuditEntry
from orders import services as orders
from orders.models import CustomerOrder, Dispatch, DispatchAllocation
from recalls import services as recalls
from recalls.models import InvestigationNote, RecallCase, RecallDecision, RecallReport
from stock import services as stock
from stock.models import BatchReceipt, StockAdjustment, StockMovement, StockRestriction, StockTransfer, SupplierBatch
from tests.conftest import FAR, balance, order, receive
from tests.site import covers, rows, words
from tests.test_requirements import delivery, fresh, order_form, send, today

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def b(w):
    return receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch


@pytest.fixture
def breaks(monkeypatch, client):
    """Makes the database fail at the very last write of an action, as a crash half way through would."""
    client.raise_request_exception = False

    def arrange(module, name="record"):
        def fail(*args, **kwargs):
            raise DatabaseError("server has gone away")
        monkeypatch.setattr(f"{module}.{name}", fail)
    return arrange


def shelf(batch, location):
    row = balance(batch, location)
    return row.on_hand, row.reserved, row.available


def assert_nothing_saved(page):
    assert page.status_code == 500 and "Nothing was saved" in words(page)


# ---------------------------------------------------------------- UC-01 products and suppliers

@covers("UC-01 main")
def test_uc01_main(w, site):
    assert site.get(w.manager, "product_new").status_code == 200
    page = site.post(w.manager, "product_new", sku="RICE", name="Rice", unit="bags", storage_notes="Dry", is_active="on")
    assert "RICE Rice saved" in words(page)
    rice = Product.objects.get(sku="RICE")
    site.post(w.manager, "product_edit", rice.pk, sku="RICE", name="Brown Rice", unit="bags", storage_notes="Cool and dry", is_active="on")
    assert "Brown Rice" in words(site.get(w.staff, "product_list", q="RICE"))
    assert "Cool and dry" in words(site.get(w.staff, "product_detail", rice.pk))
    assert "saved" in words(site.post(w.manager, "supplier_new", name="Coast Mills", phone="592-1", is_active="on"))
    mill = Supplier.objects.get(name="Coast Mills")
    assert "Coast Mills" in words(site.get(w.staff, "supplier_list", q="coast"))
    for kind, obj in (("product", rice), ("supplier", mill)):  # nothing refers to them, so they can go
        assert "deleted" in words(site.post(w.manager, f"{kind}_delete", obj.pk))
        assert not type(obj).objects.filter(pk=obj.pk).exists()


@covers("UC-01 A1")
def test_uc01_a1_missing_information(w, site):
    page = site.post(w.manager, "product_new", sku="", name="", unit="")
    assert set(page.context["form"].errors) == {"sku", "name", "unit"} and "saved" not in words(page)
    assert list(site.post(w.manager, "supplier_new", name="").context["form"].errors) == ["name"]
    assert (Product.objects.count(), Supplier.objects.count()) == (2, 2)


@covers("UC-01 A2")
def test_uc01_a2_save_failure(w, site, breaks):
    breaks("catalog.views", "record_change")
    breaks("catalog.views")
    assert_nothing_saved(site.post(w.manager, "product_edit", w.milk.pk, sku="MILK", name="Changed", unit="cases", is_active="on"))
    assert_nothing_saved(site.post(w.manager, "supplier_new", name="Half saved"))
    assert fresh(w.milk).name == "Milk" and not Supplier.objects.filter(name="Half saved").exists()


@covers("UC-01 A3")
def test_uc01_a3_deleting_a_record_in_use(w, b, site):
    for kind, obj in (("product", w.milk), ("supplier", w.supplier)):
        assert "Make it inactive instead" in words(site.post(w.manager, f"{kind}_delete", obj.pk))
    assert fresh(b).product == w.milk and fresh(b).supplier == w.supplier


@covers("UC-01 A4")
def test_uc01_a4_duplicate_sku(w, site):
    page = site.post(w.manager, "product_new", sku="MILK", name="Milk again", unit="cases")
    assert page.status_code == 422 and w.milk.get_absolute_url() in page.content.decode()
    assert Product.objects.filter(name="Milk again").count() == 0


# ---------------------------------------------------------------- UC-02 receiving

@covers("UC-02 main")
def test_uc02_main(w, site):
    form = words(site.get(w.staff, "receipt_new"))
    for label in ("Supplier", "Product", "Supplier batch code", "Quantity", "Unit", "Expiry date", "Best before date", "Delivery reference"):
        assert label.lower() in form.lower(), label
    assert "50 cases" in words(site.post(w.staff, "receipt_new", **delivery(w)))
    receipt = BatchReceipt.objects.get()
    assert (receipt.recorded_by, receipt.batch.supplier_code) == (w.staff, "A1")
    assert StockMovement.objects.get().receipt == receipt and shelf(receipt.batch, w.georgetown) == (50, 0, 50)


@covers("UC-02 A1", "Design 1 E1")
def test_uc02_a1_missing_data(w, site):
    page = site.post(w.staff, "receipt_new", **delivery(w, supplier="", supplier_code="", quantity="", location=""))
    assert set(page.context["form"].errors) == {"supplier", "supplier_code", "quantity", "location"}
    assert 'value="DEL-1"' in page.content.decode()  # what was typed is still there to correct
    assert not SupplierBatch.objects.exists()


@covers("UC-02 A2")
def test_uc02_a2_the_same_delivery_again(w, site):
    site.post(w.staff, "receipt_new", **delivery(w))
    page = site.post(w.staff, "receipt_new", **delivery(w))
    assert page.status_code == 422 and "already recorded as" in words(page)
    assert BatchReceipt.objects.count() == 1 and shelf(SupplierBatch.objects.get(), w.georgetown)[0] == 50


@covers("UC-02 A3", "Design 1 E5")
def test_uc02_a3_save_failure(w, site, breaks):
    breaks("stock.services")
    assert_nothing_saved(site.post(w.staff, "receipt_new", **delivery(w)))
    for model in (SupplierBatch, BatchReceipt, StockMovement):
        assert not model.objects.exists()


@covers("Design 1 E2")
def test_design1_e2_bad_quantity(w, site):
    for quantity in ("0", "-1", "abc"):
        assert "quantity" in site.post(w.staff, "receipt_new", **delivery(w, quantity=quantity)).context["form"].errors
    assert not BatchReceipt.objects.exists()


@covers("Design 1 E3")
def test_design1_e3_missing_expiry_date(w, site):
    site.post(w.staff, "receipt_new", **delivery(w, expiry_date=""))
    batch = SupplierBatch.objects.get()
    assert batch.status == "on_hold" and shelf(batch, w.georgetown) == (50, 0, 0)
    assert batch.code in words(site.get(w.manager, "batches", status="inspection"))


@covers("Design 1 E4")
def test_design1_e4_fewer_units_than_ordered(w, site):
    text = words(site.post(w.staff, "receipt_new", **delivery(w, quantity="45", expected_quantity="50")))
    assert "50 (difference -5)" in text and shelf(SupplierBatch.objects.get(), w.georgetown)[0] == 45


# ---------------------------------------------------------------- UC-03 warehouse stock

@covers("UC-03 main")
def test_uc03_main(w, b, site):
    page = site.get(w.staff, "stock", location=w.georgetown.pk)
    assert [(x.batch, x.on_hand) for x in page.context["page"]] == [(b, 50)]
    site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="10")
    site.post(w.staff, "transfer_receive", StockTransfer.objects.get().pk, quantity="10", damaged="0")
    site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-2", reason="Miscount")
    site.post(w.manager, "adjustment_detail", StockAdjustment.objects.get().pk, decision="approve")
    site.post(w.staff, "withhold", b.pk, location=w.georgetown.pk, kind="quarantine", quantity="5", reason="Wet")
    page = site.get(w.staff, "batch_detail", b.pk)
    assert shelf(b, w.georgetown) == (38, 0, 33) and shelf(b, w.linden) == (10, 0, 10)
    assert [m.get_type_display() for m in page.context["movements"]] == [
        "Receipt", "Transfer sent", "Transfer received", "Adjustment down", "Withheld"]


@covers("UC-03 A1")
def test_uc03_a1_unknown_batch_or_location(w, site):
    for page in (site.get(w.staff, "batch_detail", 999999), site.get(w.staff, "transfer_new", 999999)):
        assert page.status_code == 404 and "There is no record at this address" in words(page)
    assert "No matching stock" in words(site.get(w.staff, "stock", q="nothing like this"))
    assert "No matching stock" in words(site.get(w.staff, "stock", location=w.linden.pk))


@covers("UC-03 A2")
def test_uc03_a2_more_than_there_is(w, b, site):
    order(w.clerk, w.customer, w.georgetown, (w.milk, 20))
    page = site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="31")
    assert page.status_code == 422 and "30" in words(page)
    assert shelf(b, w.georgetown) == (50, 20, 30) and not StockTransfer.objects.exists()


@covers("UC-03 A3")
def test_uc03_a3_missing_reason(w, b, site):
    for name, data in (("adjustment_new", {"change": "-2"}), ("withhold", {"kind": "quarantine", "quantity": "5"})):
        page = site.post(w.staff, name, b.pk, location=w.georgetown.pk, reason="", **data)
        assert page.status_code == 422 and list(page.context["form"].errors) == ["reason"]
    assert shelf(b, w.georgetown) == (50, 0, 50)


@covers("UC-03 A4")
def test_uc03_a4_transfer_discrepancy(w, b, site):
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(10))
    assert "A manager must resolve this" in words(site.post(w.staff, "transfer_receive", t.pk, quantity="7", damaged="0"))
    assert fresh(t).status == "discrepancy" and "Discrepancy" in words(site.get(w.manager, "transfers"))
    site.post(w.manager, "transfer_resolve", t.pk, resolution="returned", reason="Left on the dock")
    assert (fresh(t).status, shelf(b, w.georgetown)[0], shelf(b, w.linden)[0]) == ("completed", 43, 7)


@covers("UC-03 A5")
def test_uc03_a5_adjustment_waits(w, b, site):
    text = words(site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-2", reason="Miscount"))
    assert "Waiting for an operations manager" in text and shelf(b, w.georgetown)[0] == 50
    a = StockAdjustment.objects.get()
    site.post(w.manager, "adjustment_detail", a.pk, decision="reject", note="Counted again")
    assert fresh(a).status == "rejected" and shelf(b, w.georgetown)[0] == 50


@covers("UC-03 A6")
def test_uc03_a6_in_transit(w, b, site):
    stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(10))
    page = site.post(w.clerk, "order_new", **order_form(w, (w.milk, 5), location=w.linden.pk))
    assert "Linden has no available stock of MILK Milk" in words(page)


@covers("UC-03 A7")
def test_uc03_a7_quarantine_release(w, b, site):
    r = stock.withhold(w.staff, b, location=w.georgetown, kind="quarantine", quantity=D(5), reason="Wet")
    data = {"action": "release", "quantity": "5", "reason": "Dry", "evidence": "Inspected"}
    assert site.post(w.staff, "restriction_decide", r.pk, **data).status_code == 403
    assert site.post(w.manager, "restriction_decide", r.pk, **{**data, "evidence": ""}).status_code == 422
    assert shelf(b, w.georgetown)[2] == 45
    assert "Dry" in words(site.post(w.manager, "restriction_decide", r.pk, **data)) and shelf(b, w.georgetown)[2] == 50


def test_uc03_a_failed_movement_keeps_the_previous_stock(w, b, site, breaks):
    breaks("stock.services")
    assert_nothing_saved(site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="10"))
    assert shelf(b, w.georgetown) == (50, 0, 50) and StockMovement.objects.count() == 1


# ---------------------------------------------------------------- UC-04 orders

@covers("UC-04 main")
def test_uc04_main(w, b, site):
    site.post(w.clerk, "order_new", **order_form(w, (w.milk, 60), then="draft"))
    o = CustomerOrder.objects.get()
    text = words(site.post(w.clerk, "order_confirm", o.pk))
    line = fresh(o).lines.get()
    assert (line.reserved, line.unallocated) == (50, 10) and "Pending" in text and o.code in text


@covers("UC-04 A1", "Design 2 E1")
def test_uc04_a1_no_stock_at_all(w, b, site):
    page = site.post(w.clerk, "order_new", **order_form(w, (w.milk, 5), (w.salt, 5)))
    assert page.status_code == 422 and "Georgetown has no available stock of SALT Salt, so nothing was confirmed or reserved." in words(page)
    assert not CustomerOrder.objects.exists() and shelf(b, w.georgetown)[1] == 0


@covers("UC-04 A2", "Design 2 E2")
def test_uc04_a2_missing_details(w, b, site):
    page = site.post(w.clerk, "order_new", **order_form(w, (w.milk, 5), customer="", location="", requested_date=""))
    assert set(page.context["form"].errors) == {"customer", "location", "requested_date"}
    assert "Add at least one product" in words(site.post(w.clerk, "order_new", **order_form(w)))
    assert site.post(w.clerk, "order_new", **order_form(w, (w.milk, 0))).status_code == 422
    assert not CustomerOrder.objects.exists()


@covers("UC-04 A3")
def test_uc04_a3_changes_follow_the_status(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5), confirm=False)
    site.post(w.clerk, "order_edit", o.pk, **order_form(w, (w.milk, 8), then="draft"))
    assert o.lines.get().quantity == 8
    site.post(w.clerk, "order_confirm", o.pk)
    assert "Only a draft can be rewritten" in words(site.post(w.clerk, "order_edit", o.pk, **order_form(w, (w.milk, 1))))
    assert "Cancel it instead" in words(site.post(w.clerk, "order_delete", o.pk))
    send(site, w.clerk, o, b, w.georgetown, 8)
    assert "It stays in the records" in words(site.post(w.clerk, "order_delete", o.pk)) and fresh(o).status == "full"
    draft = order(w.clerk, w.customer, w.georgetown, (w.milk, 5), confirm=False)
    assert f"{draft.code} deleted" in words(site.post(w.clerk, "order_delete", draft.pk))
    assert not CustomerOrder.objects.filter(pk=draft.pk).exists()
    assert AuditEntry.objects.get(action="order_deleted").changes["lines"] == ["MILK Milk x 5"]


@covers("UC-04 A4", "Design 2 E5")
def test_uc04_a4_draft(w, b, site):
    text = words(site.post(w.clerk, "order_new", **order_form(w, (w.milk, 5), then="draft")))
    assert "No stock is reserved yet" in text and shelf(b, w.georgetown) == (50, 0, 50)


@covers("UC-04 A5", "Design 2 E3")
def test_uc04_a5_partial_reservation(w, b, site):
    site.post(w.clerk, "order_new", **order_form(w, (w.milk, 70)))
    line = rows(site.get(w.clerk, "order_detail", CustomerOrder.objects.get().pk), "lines")[0]
    assert line[4:6] == ["50", "20"]


@covers("UC-04 A6", "Design 2 E4")
def test_uc04_a6_already_reserved(w, b, site):
    order(w.clerk, w.customer, w.georgetown, (w.milk, 50))
    page = site.post(w.clerk, "order_new", **order_form(w, (w.milk, 1)))
    assert "no available stock of MILK Milk" in words(page) and shelf(b, w.georgetown) == (50, 50, 0)


@covers("UC-04 A7", "UC-04 A8", "Design 2 E6")
def test_uc04_a7_a8_cancel_and_reduce(w, b, site):
    first, second = (order(w.clerk, w.customer, w.georgetown, (w.milk, 10)) for _ in range(2))
    site.post(w.clerk, "line_quantity", first.lines.get().pk, quantity="3")
    assert shelf(b, w.georgetown) == (50, 13, 37)
    assert "Cancelled" in words(site.post(w.clerk, "order_cancel", second.pk, reason="Closed"))
    assert shelf(b, w.georgetown) == (50, 3, 47)


@covers("UC-04 A9")
def test_uc04_a9_return(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 10)
    site.post(w.clerk, "return_new", DispatchAllocation.objects.get().pk, location=w.georgetown.pk, quantity="4", reason="Dented")
    assert shelf(b, w.georgetown) == (44, 0, 40)
    site.post(w.manager, "restriction_decide", StockRestriction.objects.get().pk, action="dispose", quantity="4", reason="Unsafe", evidence="Seen")
    assert shelf(b, w.georgetown) == (40, 0, 40)


def test_uc04_a_failed_save_leaves_no_order(w, b, site, breaks):
    breaks("orders.services")
    assert_nothing_saved(site.post(w.clerk, "order_new", **order_form(w, (w.milk, 5))))
    assert not CustomerOrder.objects.exists() and shelf(b, w.georgetown)[1] == 0


# ---------------------------------------------------------------- UC-05 dispatch

@covers("UC-05 main")
def test_uc05_main(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    page = site.get(w.clerk, "dispatch_new", o.pk)
    assert "10 cases outstanding" in words(page) and page.context["lines"][0].options[0]["batch"] == b
    send(site, w.clerk, o, b, w.georgetown, 10)
    a = DispatchAllocation.objects.select_related("dispatch").get()
    assert (a.batch, a.location, a.quantity, a.dispatch.dispatched_by) == (b, w.georgetown, 10, w.clerk)
    assert shelf(b, w.georgetown) == (40, 0, 40) and fresh(o).status == "full"
    assert a.dispatch.code in words(site.get(w.clerk, "order_detail", o.pk))


@covers("UC-05 A1")
def test_uc05_a1_no_batch_chosen(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    salt = receive(w.staff, w.salt, w.supplier, w.georgetown, 5).batch
    line = o.lines.get().pk
    pages = [site.post(w.clerk, "dispatch_new", o.pk),
             site.post(w.clerk, "dispatch_new", o.pk, **{f"q-{line}-{salt.pk}-{w.georgetown.pk}": "1"}),  # another product's batch
             site.post(w.clerk, "dispatch_new", o.pk, **{f"q-{line}-999999-{w.georgetown.pk}": "1"})]
    assert "Enter the quantity sent from at least one batch" in words(pages[0])
    assert all(p.status_code in (404, 422) for p in pages) and not Dispatch.objects.exists()


@covers("UC-05 A2", "Design 3 E2")
def test_uc05_a2_recalled(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    recalls.decide(w.manager, recalls.flag_batch(w.staff, b, location=w.georgetown, reason="x"), action="confirm", reason="Notice")
    page = send(site, w.clerk, o, b, w.georgetown, 10)
    assert page.status_code == 422 and f"{b.code} (A1) is Recalled" in words(page) and shelf(b, w.georgetown)[0] == 50


@covers("UC-05 A3", "UC-05 A8", "Design 3 E4")
def test_uc05_a3_a8_shortage(w, site):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 6).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    page = send(site, w.clerk, o, batch, w.georgetown, 10)
    assert "4 short" in words(page) and not Dispatch.objects.exists() and shelf(batch, w.georgetown)[0] == 6
    send(site, w.clerk, o, batch, w.georgetown, 10, mode="available")
    assert DispatchAllocation.objects.get().quantity == 6 and o.lines.get().outstanding == 4


@covers("UC-05 A4")
def test_uc05_a4_suggested_order(w, site):
    for code, days in (("later", 90), ("sooner", 20)):
        receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code=code, expiry=today(days))
    for code, ago in (("newer", 1), ("older", 8)):
        receive(w.staff, w.salt, w.supplier, w.georgetown, 5, code=code, on=today(-ago))
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 7), (w.salt, 7))
    lines = {x.product.sku: [y["batch"].supplier_code for y in x.options] for x in site.get(w.clerk, "dispatch_new", o.pk).context["lines"]}
    assert lines == {"MILK": ["sooner", "later"], "SALT": ["older", "newer"]}


@covers("UC-05 A5")
def test_uc05_a5_passed_dates(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    for field, label in (("expiry_date", "expiry date"), ("best_before_date", "best before date")):
        SupplierBatch.objects.filter(pk=b.pk).update(expiry_date=FAR, best_before_date=None)
        SupplierBatch.objects.filter(pk=b.pk).update(**{field: today(-3)})
        text = words(send(site, w.clerk, o, b, w.georgetown, 5))
        assert f"passed its {label} on {today(-3):%-d %b %Y}" in text
    assert not Dispatch.objects.exists()


@covers("UC-05 A6", "Design 3 E3")
def test_uc05_a6_reallocation(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    other = receive(w.staff, w.milk, w.supplier, w.georgetown, 9, code="A2").batch
    recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    assert o.code in words(site.get(w.clerk, "orders", status="reallocate"))
    assert "Reallocate the order to use other stock" in words(site.get(w.clerk, "dispatch_new", o.pk))
    site.post(w.clerk, "order_reallocate", o.pk)
    assert [(r.batch, r.quantity) for r in o.lines.get().reservations.filter(quantity__gt=0)] == [(other, 5)]
    assert o.code not in words(site.get(w.clerk, "orders", status="reallocate"))


@covers("UC-05 A7")
def test_uc05_a7_partial(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 4)
    line = o.lines.get()
    assert (line.dispatched, line.outstanding, line.reserved, fresh(o).status) == (4, 6, 6, "partial")


@covers("Design 3 E1")
def test_design3_e1_finished_orders(w, b, site):
    done = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    send(site, w.clerk, done, b, w.georgetown, 5)
    gone = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    orders.cancel_order(w.clerk, gone, "x")
    for o in (done, gone):
        assert "nothing can be dispatched against it" in words(send(site, w.clerk, o, b, w.georgetown, 1))
    assert Dispatch.objects.count() == 1


@covers("Design 3 E5")
def test_design3_e5_sent_twice(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    token = "7a5b7a34-0c0c-4a53-9d5e-6f2a1b1c1d1e"
    send(site, w.clerk, o, b, w.georgetown, 5, token=token)
    assert "already been recorded" in words(send(site, w.clerk, o, b, w.georgetown, 5, token=token))
    assert Dispatch.objects.count() == 1 and shelf(b, w.georgetown)[0] == 45


@covers("Design 3 E6")
def test_design3_e6_transaction_fails(w, b, site, breaks):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    breaks("orders.services")
    assert_nothing_saved(send(site, w.clerk, o, b, w.georgetown, 10))
    assert not Dispatch.objects.exists() and shelf(b, w.georgetown) == (50, 10, 40) and fresh(o).status == "pending"


# ---------------------------------------------------------------- UC-06 recalls (design use cases 4 and 6)

@covers("UC-06 main")
def test_uc06_main(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    assert site.get(w.staff, "batches", q="A1").context["page"][0] == b
    assert 'class="count"' not in site.get(w.manager, "dashboard").content.decode()
    site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Swollen cartons")
    assert not any(x.available for x in b.balances.all())
    for page in ("dashboard", "stock", "orders"):  # the manager is told wherever they are
        response = site.get(w.manager, page)
        assert response.context["alerts"]["recalls"] == 1 and "1<span class=\"sr\"> waiting for you" in response.content.decode()
    assert "recalls" not in site.get(w.staff, "dashboard").context["alerts"]
    case = RecallCase.objects.get()
    review = words(site.get(w.manager, "recall_detail", case.pk))
    for value in ("Swollen cartons", "Georgetown 50 Applied", "Linden 30 Applied", "Receipt", "Staff (staff)"):
        assert value in review, value
    site.post(w.manager, "recall_decide", case.pk, action="confirm", reason="Lab result")
    assert fresh(b).status == "recalled" and site.get(w.manager, "dashboard").context["alerts"]["recalls"] == 0


@covers("UC-06 A1", "Design 4 E1")
def test_uc06_a1_unknown_batch(w, site):
    assert "No matching batch" in words(site.get(w.staff, "batches", q="NOPE"))
    assert site.post(w.staff, "flag", 999999, location=w.georgetown.pk, reason="x").status_code == 404
    assert not RecallCase.objects.exists()


@covers("UC-06 A2", "Design 6 E2")
def test_uc06_a2_missing_reason(w, b, site):
    page = site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="")
    assert "Describe the suspected issue" in words(page) and not RecallCase.objects.exists()
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    page = site.post(w.manager, "recall_decide", case.pk, action="confirm", reason="")
    assert list(page.context["form"].errors) == ["reason"] and fresh(case).status == "suspected" and not RecallDecision.objects.exists()


@pytest.fixture
def linden_hold(w, monkeypatch):
    real, state = recalls._hold_location, {"broken": True}

    def hold(row):
        if state["broken"] and row.location == w.linden:
            raise DatabaseError("lock wait timeout")
        real(row)

    monkeypatch.setattr(recalls, "_hold_location", hold)
    return state


@covers("UC-06 A3")
def test_uc06_a3_a_confirmed_recall_that_is_not_complete(w, b, site, linden_hold):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    linden_hold["broken"] = False
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    linden_hold["broken"] = True
    text = words(site.post(w.manager, "recall_decide", case.pk, action="confirm", reason="Notice"))
    assert f"{case.code}: Pending attention" in text and "The hold couldn't be applied at every location" in text
    assert fresh(case).status == "attention" and not fresh(b).sendable


@covers("UC-06 A4", "Design 4 E3")
def test_uc06_a4_retry_the_hold(w, b, site, linden_hold):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    text = words(site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Smell"))
    case = RecallCase.objects.get()
    assert "the hold failed at some locations" in text and "Linden 30 Pending attention" in text
    o = order(w.clerk, w.customer, w.linden, (w.milk, 1), confirm=False)
    assert "On hold" in words(site.post(w.clerk, "order_confirm", o.pk))  # still blocked meanwhile
    assert "still fails" in words(site.post(w.staff, "recall_retry", case.pk))
    linden_hold["broken"] = False
    assert "now held at every location" in words(site.post(w.staff, "recall_retry", case.pk))
    assert fresh(case).status == "suspected" and balance(b, w.linden).on_hold


@covers("UC-06 A5", "Design 4 E2")
def test_uc06_a5_missing_location(w, b, site):
    page = site.post(w.staff, "flag", b.pk, location="", reason="")
    assert set(page.context["form"].errors) == {"location", "reason"}
    assert not RecallCase.objects.exists() and fresh(b).status == "available"


@covers("UC-06 A6", "Design 6 E1")
def test_uc06_a6_unauthorised_decision(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    for user in (w.staff, w.clerk, w.officer, w.admin):
        for name in ("recall_decide", "recall_reverse"):
            page = site.post(user, name, case.pk, action="release", reviewed="on", reason="x", evidence="y")
            assert page.status_code == 403 and "isn't allowed to" in words(page)
    assert fresh(case).status == "suspected" and AuditEntry.objects.filter(action="access_denied").count() == 8


@covers("UC-06 A7", "Design 6 E4")
def test_uc06_a7_reversal(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    recalls.decide(w.manager, case, action="confirm", reason="Notice")
    site.post(w.manager, "recall_reverse", case.pk, reviewed="on", reason="Wrong code", evidence="Letter")
    assert [d.action for d in case.decisions.order_by("id")] == ["confirm", "reverse"] and shelf(b, w.georgetown)[2] == 50
    assert "Reversed" in words(site.get(w.officer, "recalls"))


@covers("Design 4 E4")
def test_design4_e4_flag_save_fails(w, b, site, breaks):
    breaks("recalls.services")
    assert_nothing_saved(site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Smell"))
    assert not RecallCase.objects.exists() and fresh(b).status == "available"


@covers("Design 6 E3")
def test_design6_e3_release(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    assert list(site.post(w.manager, "recall_decide", case.pk, action="release", reason="Safe").context["form"].errors) == ["evidence"]
    assert "Tested clean" in words(site.post(w.manager, "recall_decide", case.pk, action="release", reason="Safe", evidence="Tested clean"))
    assert shelf(b, w.georgetown)[2] == 50


@covers("Design 6 E5")
def test_design6_e5_decision_save_fails(w, b, site, breaks):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    breaks("recalls.services")
    assert_nothing_saved(site.post(w.manager, "recall_decide", case.pk, action="release", reason="Safe", evidence="Tested"))
    assert fresh(case).status == "suspected" and fresh(b).status == "on_hold" and not RecallDecision.objects.exists()


# ---------------------------------------------------------------- UC-07 trace

@covers("UC-07 main")
def test_uc07_main(w, b, site):
    stock.receive_transfer(w.staff, stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(5))
    sent, waiting = (order(w.clerk, w.customer, w.georgetown, (w.milk, 10)) for _ in range(2))
    send(site, w.clerk, sent, b, w.georgetown, 10)
    assert site.get(w.officer, "batches", q="Fresh").context["page"][0] == b
    page = site.get(w.officer, "batch_trace", b.pk)
    assert [r[2] for r in rows(page, "supplied")] == [sent.code] and [r[1] for r in rows(page, "outstanding")] == [waiting.code]
    assert [r[:2] for r in rows(page, "remaining")] == [["Georgetown", "35"], ["Linden", "5"]]
    assert "Rang the kitchen" in words(site.post(w.officer, "note_add", b.pk, text="Rang the kitchen"))
    # and back from the order to where its goods came from
    back = rows(site.get(w.officer, "order_trace", sent.pk), "sources")
    assert back[0][3].startswith(b.code) and "Fresh Farms Ltd." in back[0][5] and b.receipts.get().delivery_reference in back[0][6]


@covers("UC-07 A1", "Design 5 E1")
def test_uc07_a1_no_match(w, site):
    assert "No matching batch" in words(site.get(w.officer, "batches", q="ZZZ"))
    assert site.get(w.officer, "batch_trace", 999999).status_code == 404


@covers("UC-07 A2", "Design 5 E3")
def test_uc07_a2_missing_links(w, site):
    batch = SupplierBatch.objects.create(supplier=w.supplier, product=w.milk, supplier_code="OLD")
    text = words(site.get(w.officer, "batch_trace", batch.pk))
    assert "incomplete" in text and "Receipts:" in text and "Movement history:" in text
    assert "No customer has received this batch" not in text  # missing records prove nothing


@covers("Design 5 E2")
def test_design5_e2_never_dispatched(w, b, site):
    page = site.get(w.officer, "batch_trace", b.pk)
    assert "No customer has received this batch" in words(page) and rows(page, "remaining")[0][1] == "50"


@covers("Design 5 E4")
def test_design5_e4_customer_details_concealed(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 10)
    assert w.customer.phone in words(site.get(w.officer, "batch_trace", b.pk))
    type(w.staff).objects.filter(pk=w.staff.pk).update(extra_permissions=["trace.view"])
    page = site.get(fresh(w.staff), "batch_trace", b.pk)
    assert o.code in words(page) and w.customer.phone not in page.content.decode()


def test_uc07_a_trace_that_breaks_says_so(w, b, site, monkeypatch):
    monkeypatch.setattr("recalls.views.build", lambda batch: (_ for _ in ()).throw(DatabaseError("gone")))
    page = site.get(w.officer, "batch_trace", b.pk)
    text = words(page)
    assert page.status_code == 500 and "couldn't be read from the database" in text and "no conclusion can be drawn about affected customers" in text


# ---------------------------------------------------------------- UC-08 reports

@covers("UC-08 main")
def test_uc08_main(w, b, site):
    sent, waiting = (order(w.clerk, w.customer, w.georgetown, (w.milk, 10)) for _ in range(2))
    send(site, w.clerk, sent, b, w.georgetown, 10)
    page = site.post(w.officer, "report_generate", b.pk)
    report = RecallReport.objects.get()
    assert "Review this report" in words(page) and sent.code in words(page) and waiting.code in words(page)
    site.post(w.officer, "note_add", b.pk, text="Kitchen has set it aside")
    assert "Confirmed report" in words(site.post(w.officer, "report_confirm", report.pk))
    response = site.get(w.officer, "report_pdf", report.pk)
    text = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)
    assert sent.code in text and "Kitchen has set it aside" in text
    entry = AuditEntry.objects.get(action="report_exported")
    assert entry.user == w.officer and report.code in entry.object_label


@covers("UC-08 A1", "UC-08 A4", "Design 7 E1")
def test_uc08_a1_a4_incomplete(w, site):
    batch = SupplierBatch.objects.create(supplier=w.supplier, product=w.milk, supplier_code="OLD")
    text = words(site.post(w.officer, "report_generate", batch.pk))
    report = RecallReport.objects.get()
    assert "This report is incomplete" in text and "Incomplete" in text
    pdf = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(site.get(w.officer, "report_pdf", report.pk).content)).pages)
    assert "incomplete" in pdf.lower() and "Receipts" in pdf


@covers("UC-08 A2", "UC-08 A6", "Design 7 E3")
def test_uc08_a2_a6_generation_fails(w, b, site, monkeypatch):
    for broken in ("build", "record"):  # while reading the records, and while saving the report
        with monkeypatch.context() as m:
            m.setattr(f"recalls.services.{broken}", lambda *a, **k: (_ for _ in ()).throw(DatabaseError("gone")))
            page = site.post(w.officer, "report_generate", b.pk)
        text = words(page)
        assert page.status_code == 500 and f"The report of {b.code} couldn't be completed" in text and "Report generated" not in text
        assert not RecallReport.objects.exists()
    assert AuditEntry.objects.filter(action="report_failed").count() == 2


@covers("UC-08 A3", "UC-08 A5", "Design 7 E4")
def test_uc08_a3_a5_export_fails_then_works(w, b, site, monkeypatch):
    report = recalls.generate_report(w.officer, b)
    with monkeypatch.context() as m:
        m.setattr("recalls.views.render_pdf", lambda *a: 1 / 0)
        site.client.force_login(w.officer)
        page = site.client.get(reverse("report_pdf", args=[report.pk]), follow=True)
        assert "couldn't be created" in words(page) and "Export PDF" in page.content.decode()  # the report and the button are still there
    assert site.get(w.officer, "report_pdf", report.pk).content.startswith(b"%PDF")


@covers("UC-08 A7")
def test_uc08_a7_outstanding_is_separate(w, b, site):
    waiting = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    page = site.post(w.officer, "report_generate", b.pk)
    assert [r[1] for r in rows(page, "outstanding")] == [waiting.code]
    assert waiting.code not in str(rows(page, "supplied"))


@covers("Design 7 E2")
def test_design7_e2_no_longer_matches(w, b, site):
    site.post(w.officer, "report_generate", b.pk)
    report = RecallReport.objects.get()
    stock.withhold(w.staff, b, location=w.georgetown, kind="damaged", quantity=D(1), reason="Torn")
    assert "The records have changed" in words(site.get(w.officer, "report_detail", report.pk))
    site.post(w.officer, "report_confirm", report.pk)
    assert fresh(report).confirmed_at is None


# ---------------------------------------------------------------- UC-09 access and history

@covers("UC-09 main")
def test_uc09_main(w, client):
    assert client.post("/login/", {"username": "clerk", "password": "correct-horse-7"}).url == "/"
    client.post(reverse("customer_new"), {"name": "Riverside", "phone": "592-2", "delivery_address": "3 Fictional St", "is_active": "on"})
    client.post(reverse("logout"))
    client.post("/login/", {"username": "manager", "password": "correct-horse-7"})
    text = words(client.get(reverse("history")))
    assert "Riverside" in text and "clerk" in text
    assert AuditEntry.objects.get(action="customer_created").user == w.clerk
    assert {"login", "logout"} <= set(AuditEntry.objects.values_list("action", flat=True))


@covers("UC-09 A1")
def test_uc09_a1_login_first(w, b, client):
    for name, args in (("dashboard", []), ("stock", []), ("batch_trace", [b.pk]), ("history", []), ("receipt_new", [])):
        page = client.get(reverse(name, args=args))
        assert page.status_code == 302 and page.url.startswith("/login/?next=")
    assert client.post(reverse("receipt_new"), delivery(w)).url.startswith("/login/") and BatchReceipt.objects.count() == 1


@covers("UC-09 A2")
def test_uc09_a2_denied(w, site):
    page = site.get(w.clerk, "history")
    assert page.status_code == 403 and "You can't do this" in words(page) and "Your role (Order and dispatch staff) isn't allowed to" in words(page)


@covers("UC-09 A3")
def test_uc09_a3_customer_details(w, site):
    for user in (w.staff, w.executive, w.auditor):
        text = words(site.get(user, "customer_detail", w.customer.pk))
        assert "Your role doesn't include customer contact" in text and w.customer.phone not in text and "1 Fictional St" not in text


@covers("UC-09 A4")
def test_uc09_a4_no_history_no_change(w, b, site, breaks):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5), confirm=False)
    breaks("catalog.views", "record_change")
    for module in ("catalog.views", "stock.services", "orders.services", "recalls.services", "accounts.views"):
        breaks(module)
    for user, name, args, data in (
        (w.manager, "customer_edit", [w.customer.pk], {"name": "X", "phone": "1", "delivery_address": "1", "is_active": "on"}),
        (w.staff, "receipt_new", [], delivery(w)), (w.clerk, "order_confirm", [o.pk], {}), (w.clerk, "order_delete", [o.pk], {}),
        (w.officer, "note_add", [b.pk], {"text": "n"}),
        (w.admin, "user_new", [], {"username": "ghost", "full_name": "G", "role": "auditor", "is_active": "on", "password": "first-login-55"})):
        assert_nothing_saved(site.post(user, name, *args, **data))
    assert fresh(w.customer).name == "Palm Court" and fresh(o).status == "draft" and BatchReceipt.objects.count() == 1
    assert not InvestigationNote.objects.exists() and not type(w.admin).objects.filter(username="ghost").exists()


@covers("UC-09 A5")
def test_uc09_a5_history_is_fixed(w, b):
    before = list(AuditEntry.objects.values())
    for sql in ("DELETE FROM core_auditentry", "UPDATE core_auditentry SET username = 'x'"):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as c:
            c.execute(sql)
    assert list(AuditEntry.objects.values()) == before


def test_uc09_history_that_cannot_be_read_is_reported(w, site, monkeypatch):
    site.client.raise_request_exception = False
    monkeypatch.setattr("core.views.Paginator", lambda *a: (_ for _ in ()).throw(DatabaseError("gone")))
    page = site.get(w.manager, "history")
    assert page.status_code == 500 and "That doesn't mean there are no records" in words(page)
