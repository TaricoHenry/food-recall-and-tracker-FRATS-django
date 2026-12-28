"""One test per functional requirement, FR-001 to FR-096, against its own acceptance criterion and through the real pages."""

import csv
import io
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction
from django.urls import get_resolver, reverse
from django.utils import timezone
from openpyxl import load_workbook
from pypdf import PdfReader

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Customer, Product, Supplier
from core.models import AuditEntry
from orders import services as orders
from orders.models import CustomerOrder, Dispatch, DispatchAllocation, StockReservation
from recalls import services as recalls
from recalls.models import RecallCase, RecallReport
from stock import services as stock
from stock.models import BatchReceipt, StockAdjustment, StockMovement, StockRestriction, StockTransfer, SupplierBatch
from tests.conftest import FAR, balance, make_user, order, receive
from tests.site import covers, rows, words

pytestmark = pytest.mark.django_db
D = Decimal


def fresh(obj):
    return type(obj).objects.get(pk=obj.pk)


def today(offset=0):
    return timezone.localdate() + timedelta(days=offset)


def delivery(w, **changes):
    return {"supplier": w.supplier.pk, "product": w.milk.pk, "supplier_code": "A1", "quantity": "50", "unit": "cases",
            "received_on": today().isoformat(), "expiry_date": FAR.isoformat(), "delivery_reference": "DEL-1", "location": w.georgetown.pk, **changes}


def pick_name(o, batch, location):
    return f"q-{o.lines.get(product=batch.product).pk}-{batch.pk}-{location.pk}"


def send(site, user, o, batch, location, quantity, **extra):
    return site.post(user, "dispatch_new", o.pk, **{pick_name(o, batch, location): str(quantity)}, **extra)


@pytest.fixture
def b(w):
    """50 cases of milk at Georgetown."""
    return receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch


# ---------------------------------------------------------------- SF-01 products and suppliers

@covers("FR-001")
def test_fr001_two_products_cannot_share_a_sku(w, site):
    for sku in ("MILK", "milk"):
        assert site.post(w.manager, "product_new", sku=sku, name="Other", unit="cases").status_code == 422
    assert Product.objects.filter(sku="MILK").count() == 1


@covers("FR-002")
def test_fr002_a_saved_product_is_found_by_search(w, site):
    page = site.post(w.manager, "product_new", sku="TUNA-5", name="Canned Tuna", unit="cartons", storage_notes="Keep dry", is_active="on")
    assert "TUNA-5" in words(page) and "cartons" in words(page) and "Keep dry" in words(page)
    assert "Canned Tuna" in words(site.get(w.manager, "product_list", q="TUNA-5"))


@covers("FR-003")
def test_fr003_products_say_if_they_need_an_expiry_date(w, site):
    site.post(w.staff, "receipt_new", **delivery(w, expiry_date=""))
    site.post(w.staff, "receipt_new", **delivery(w, product=w.salt.pk, unit="bags", expiry_date="", delivery_reference="DEL-2"))
    dated, undated = SupplierBatch.objects.get(product=w.milk), SupplierBatch.objects.get(product=w.salt)
    assert not dated.sendable and undated.sendable


@covers("FR-004")
def test_fr004_a_saved_supplier_can_be_found_and_chosen(w, site):
    site.post(w.manager, "supplier_new", name="Harbour View Foods", phone="592-000-7777", is_active="on")
    made = Supplier.objects.get(name="Harbour View Foods")
    assert "Harbour View Foods" in words(site.get(w.staff, "supplier_list", q="harbour"))
    assert made in site.get(w.staff, "receipt_new").context["form"].fields["supplier"].queryset
    site.post(w.staff, "receipt_new", **delivery(w, supplier=made.pk))
    assert SupplierBatch.objects.get().supplier == made


@covers("FR-005")
def test_fr005_identifiers_survive_edits(w, site):
    for kind, obj, extra in (("supplier", w.supplier, {}), ("location", w.linden, {}),
                             ("customer", w.customer, {"phone": "592-1", "delivery_address": "New"})):
        code = obj.code
        assert code and site.post(w.manager, f"{kind}_edit", obj.pk, name="Renamed", is_active="on", code="HACK-1", **extra).status_code == 200
        assert (fresh(obj).code, fresh(obj).name) == (code, "Renamed")


@covers("FR-006")
def test_fr006_the_existing_product_is_shown(w, site):
    page = site.post(w.manager, "product_new", sku="MILK", name="Second", unit="cases")
    assert "Existing record: MILK Milk" in words(page) and w.milk.get_absolute_url() in page.content.decode()


@covers("FR-007")
def test_fr007_updates_show_next_time(w, site):
    site.post(w.manager, "product_edit", w.milk.pk, sku="MILK", name="Fresh Milk", unit="cases", expiry_required="on", is_active="on")
    site.post(w.manager, "supplier_edit", w.supplier.pk, name="Fresh Farms Ltd.", phone="592-123", is_active="on")
    assert "Fresh Milk" in words(site.get(w.staff, "product_detail", w.milk.pk))
    assert "592-123" in words(site.get(w.staff, "supplier_detail", w.supplier.pk))


@covers("FR-008")
def test_fr008_records_in_use_become_inactive_not_deleted(w, b, site):
    order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
    for kind, obj in (("product", w.milk), ("supplier", w.supplier), ("location", w.georgetown), ("customer", w.customer)):
        assert "can't be deleted" in words(site.post(w.manager, f"{kind}_delete", obj.pk)) and fresh(obj)
    site.post(w.manager, "product_edit", w.milk.pk, sku="MILK", name="Milk", unit="cases", expiry_required="on")
    assert w.milk not in site.get(w.staff, "receipt_new").context["form"].fields["product"].queryset
    assert "MILK" in words(site.get(w.staff, "batch_detail", b.pk))


@covers("FR-009")
def test_fr009_only_designated_staff_edit_records(w, site):
    for user in (w.staff, w.clerk, w.officer, w.executive, w.auditor):
        assert site.get(user, "product_new").status_code == 403
        assert site.post(user, "supplier_edit", w.supplier.pk, name="X").status_code == 403
    site.post(w.manager, "user_grant", w.staff.pk)  # a manager designates someone
    assert site.get(fresh(w.staff), "product_new").status_code == 200
    site.post(w.manager, "user_grant", w.staff.pk)
    assert site.get(fresh(w.staff), "product_new").status_code == 403


@covers("FR-010")
def test_fr010_partial_searches(w, site):
    for name, q, found in (("product_list", "MIL", "Milk"), ("product_list", "sal", "Salt"), ("supplier_list", "farms", "Fresh Farms Ltd.")):
        assert found in words(site.get(w.staff, name, q=q))
    assert "Milk" not in words(site.get(w.staff, "product_list", q="SAL"))


# ---------------------------------------------------------------- SF-02 receiving

@covers("FR-011", "BR-01")
def test_fr011_one_code_from_two_suppliers_is_two_batches(w, site):
    site.post(w.staff, "receipt_new", **delivery(w))
    site.post(w.staff, "receipt_new", **delivery(w, supplier=w.other_supplier.pk))
    site.post(w.staff, "receipt_new", **delivery(w, product=w.salt.pk, unit="bags"))
    assert len(site.get(w.staff, "batches", q="A1").context["page"]) == 3


@covers("FR-012")
def test_fr012_leading_zeros_are_kept(w, site):
    page = site.post(w.staff, "receipt_new", **delivery(w, supplier_code="00742"))
    assert "00742" in words(page) and SupplierBatch.objects.get().supplier_code == "00742"
    assert "00742" in words(site.get(w.staff, "stock"))


@covers("FR-013")
def test_fr013_a_receipt_shows_everything_entered(w, site):
    text = words(site.post(w.staff, "receipt_new", **delivery(
        w, supplier_code="ZX-9", quantity="37", received_on="2026-01-05", expiry_date="2027-03-04", best_before_date="2027-02-03")))
    for value in ("Fresh Farms Ltd.", "MILK", "ZX-9", "5 Jan 2026", "37 cases", "Georgetown", "DEL-1", "4 Mar 2027", "3 Feb 2027"):
        assert value in text, value


@covers("FR-014")
def test_fr014_receipts_and_movements_name_the_user(w, b, site):
    t = stock.send_transfer(w.manager, b, source=w.georgetown, destination=w.linden, quantity=D(5))
    stock.receive_transfer(w.staff, t, quantity=D(5))
    assert "Staff (staff)" in words(site.get(w.auditor, "receipt_detail", b.receipts.get().pk))
    page = words(site.get(w.auditor, "batch_detail", b.pk))
    assert "Staff (staff)" in page and "Manager (manager)" in page
    assert [m.user for m in b.movements.all()] == [w.staff, w.manager, w.staff]


@covers("FR-015")
def test_fr015_a_repeat_delivery_joins_the_batch(w, site):
    site.post(w.staff, "receipt_new", **delivery(w))
    site.post(w.staff, "receipt_new", **delivery(w, delivery_reference="DEL-2", quantity="25"))
    batch = SupplierBatch.objects.get()
    assert batch.receipts.count() == 2 and balance(batch, w.georgetown).on_hand == 75


@covers("FR-016")
def test_fr016_a_batch_keeps_its_product(w, b, site):
    other = receive(w.staff, w.milk, w.other_supplier, w.linden, 5, code="B7").batch
    for field, value in (("product", w.salt), ("supplier", w.other_supplier), ("supplier_code", "ZZ")):
        moved = fresh(b)
        setattr(moved, field, value)
        with pytest.raises(PermissionError):
            moved.save()
    page = words(site.get(w.staff, "product_detail", w.milk.pk))
    assert b.code in page and other.code in page and "Valley Wholesale" in page


@covers("FR-017", "BR-02")
def test_fr017_moving_stock_never_makes_a_batch(w, b, site):
    site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="20")
    site.post(w.staff, "transfer_receive", StockTransfer.objects.get().pk, quantity="20", damaged="0")
    assert SupplierBatch.objects.count() == 1
    assert {x.location.name: x.on_hand for x in b.balances.all()} == {"Georgetown": 30, "Linden": 20}


@covers("FR-018")
def test_fr018_two_separate_dates(w, site):
    site.post(w.staff, "receipt_new", **delivery(w, expiry_date="2027-06-30", best_before_date="2027-05-31"))
    batch = SupplierBatch.objects.get()
    text = words(site.get(w.staff, "batch_detail", batch.pk))
    assert "Expiry date 30 Jun 2027" in text and "Best before date 31 May 2027" in text


@covers("FR-019")
def test_fr019_a_missing_expiry_date_holds_and_lists_the_batch(w, site):
    site.post(w.staff, "receipt_new", **delivery(w, expiry_date=""))
    batch = SupplierBatch.objects.get()
    assert batch.status == "on_hold"
    assert batch.code in words(site.get(w.manager, "batches", status="inspection"))
    assert "batches missing an expiry date" in words(site.get(w.manager, "dashboard"))
    site.post(w.manager, "batch_dates", batch.pk, expiry_date=FAR.isoformat(), reason="Read from the carton")
    assert fresh(batch).status == "available"


@covers("FR-020")
def test_fr020_eight_of_ten_delivered(w, site):
    text = words(site.post(w.staff, "receipt_new", **delivery(w, quantity="8", expected_quantity="10")))
    assert "10 (difference -2)" in text and "DEL-1" in text
    assert balance(SupplierBatch.objects.get(), w.georgetown).on_hand == 8


@covers("FR-021")
@pytest.mark.parametrize("field", ["supplier", "product", "supplier_code", "received_on", "quantity", "unit", "location"])
def test_fr021_each_missing_detail_is_named(w, site, field):
    page = site.post(w.staff, "receipt_new", **delivery(w, **{field: ""}))
    assert page.status_code == 422 and list(page.context["form"].errors) == [field]
    assert "This field is required" in words(page) and not BatchReceipt.objects.exists()


@covers("FR-022")
@pytest.mark.parametrize("quantity", ["0", "-5", "ten", "1e999", "nan", "0.0001"])
def test_fr022_bad_quantities_are_refused(w, site, quantity):
    page = site.post(w.staff, "receipt_new", **delivery(w, quantity=quantity))
    assert page.status_code == 422 and "quantity" in page.context["form"].errors
    assert not SupplierBatch.objects.exists() and not StockMovement.objects.exists()


@covers("FR-023")
def test_fr023_one_receipt_one_movement(w, site):
    site.post(w.staff, "receipt_new", **delivery(w))
    m = StockMovement.objects.get()
    assert (m.type, m.quantity, m.destination, m.receipt.delivery_reference) == ("receipt", 50, w.georgetown, "DEL-1")


# ---------------------------------------------------------------- SF-03 stock

@covers("FR-024")
def test_fr024_location_totals_equal_their_batches(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.georgetown, 12, code="A2")
    receive(w.staff, w.salt, w.supplier, w.georgetown, 7)
    receive(w.staff, w.milk, w.supplier, w.linden, 99, code="A3")
    page = site.get(w.staff, "stock", location=w.georgetown.pk)
    shown = {}
    for row in page.context["page"]:
        assert row.location == w.georgetown
        shown[row.batch.product.name] = shown.get(row.batch.product.name, 0) + row.on_hand
    assert shown == {t["batch__product__name"]: t["on_hand"] for t in page.context["totals"]} == {"Milk": 62, "Salt": 7}


@covers("FR-025")
def test_fr025_one_batch_at_two_locations(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    table = rows(site.get(w.staff, "batch_detail", b.pk), "stock")
    assert [r[:2] for r in table] == [["Georgetown", "50"], ["Linden", "30"], ["In transit", "0"], ["Batch total", "80"]]


@covers("FR-026")
def test_fr026_transfers_need_the_role_but_no_approval(w, b, site):
    data = {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": "5"}
    for user in (w.clerk, w.officer, w.executive, w.auditor):
        assert site.post(user, "transfer_new", b.pk, **data).status_code == 403
    assert not StockTransfer.objects.exists()
    site.post(w.staff, "transfer_new", b.pk, **data)
    site.post(w.staff, "transfer_receive", StockTransfer.objects.get().pk, quantity="5", damaged="0")
    assert StockTransfer.objects.get().status == "completed" and balance(b, w.linden).available == 5


@covers("FR-027")
def test_fr027_sent_stock_is_in_transit(w, b, site):
    site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="10")
    assert balance(b, w.georgetown).on_hand == 40 and balance(b, w.linden) is None
    assert "In transit 10" in words(site.get(w.staff, "batch_detail", b.pk))
    site.post(w.staff, "transfer_receive", StockTransfer.objects.get().pk, quantity="10", damaged="0")
    assert balance(b, w.linden).on_hand == 10


@covers("FR-028")
def test_fr028_eight_of_ten_confirmed(w, b, site):
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(10))
    site.post(w.staff, "transfer_receive", t.pk, quantity="8", damaged="0")
    assert balance(b, w.linden).available == 8 and fresh(t).in_transit == 2


@covers("FR-029")
def test_fr029_a_manager_settles_differences_and_damage(w, b, site):
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(10))
    t = stock.receive_transfer(w.staff, t, quantity=D(8), damaged=D(1))
    for user in (w.staff, w.clerk, w.officer, w.admin, w.executive, w.auditor):
        assert site.post(user, "transfer_resolve", t.pk, resolution="lost", reason="x").status_code == 403
    assert site.post(w.manager, "transfer_resolve", t.pk, resolution="lost", reason="").status_code == 422
    assert fresh(t).status == "discrepancy"
    page = site.post(w.manager, "transfer_resolve", t.pk, resolution="lost", reason="Fell off the truck")
    assert "Fell off the truck" in words(page) and (fresh(t).status, fresh(t).resolved_by) == ("completed", w.manager)


@covers("FR-030")
def test_fr030_adjustments_wait_for_the_manager(w, b, site):
    site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-3", reason="Miscounted")
    a = StockAdjustment.objects.get()
    assert (a.status, balance(b, w.georgetown).on_hand) == ("pending", 50)
    for user in (w.staff, w.admin, w.clerk):
        assert site.post(user, "adjustment_detail", a.pk, decision="approve").status_code == 403
    assert balance(b, w.georgetown).on_hand == 50
    text = words(site.post(w.manager, "adjustment_detail", a.pk, decision="approve"))
    assert balance(b, w.georgetown).on_hand == 47
    for value in (b.code, "Georgetown", "-3 cases", "Miscounted", f"{timezone.localdate():%-d %b %Y}", "Staff (staff)", "Manager (manager)"):
        assert value in text, value


@covers("FR-031")
def test_fr031_original_and_correction_both_show(w, b, site):
    original = b.movements.get()
    site.post(w.staff, reverse("adjustment_new", args=[b.pk]) + f"?corrects={original.pk}", location=w.georgetown.pk, change="-5", reason="Typing error")
    site.post(w.manager, "adjustment_detail", StockAdjustment.objects.get().pk, decision="approve")
    text = words(site.get(w.staff, "batch_detail", b.pk))
    assert "Receipt 50" in text and "Adjustment down 5" in text and "Typing error" in text
    assert StockAdjustment.objects.get().corrects == original and fresh(original).quantity == 50


@covers("FR-032")
@pytest.mark.parametrize("action,left,movement", [("dispose", 46, "Disposal"), ("supplier", 46, "Returned to supplier")])
def test_fr032_damaged_stock_stays_traceable(w, b, site, action, left, movement):
    site.post(w.staff, "withhold", b.pk, location=w.georgetown.pk, kind="damaged", quantity="4", reason="Crushed")
    r = StockRestriction.objects.get()
    assert (balance(b, w.georgetown).on_hand, balance(b, w.georgetown).available) == (50, 46)
    text = words(site.get(w.staff, "batch_detail", b.pk))
    assert "Damaged Georgetown 4 Crushed" in text
    site.post(w.manager, "restriction_decide", r.pk, action=action, quantity="4", reason="Not fit for sale", evidence="Photo 12")
    text = words(site.get(w.staff, "batch_detail", b.pk))
    assert balance(b, w.georgetown).on_hand == left and f"{movement} 4 Georgetown" in text


@covers("FR-033")
def test_fr033_withholding_lowers_available_only(w, b, site):
    site.post(w.staff, "withhold", b.pk, location=w.georgetown.pk, kind="quarantine", quantity="5", reason="Under investigation")
    assert rows(site.get(w.staff, "batch_detail", b.pk), "stock")[0][:5] == ["Georgetown", "50", "0", "5", "45"]


@covers("FR-034")
def test_fr034_held_and_recalled_stock(w, b, site):
    data = {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": "5"}
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    page = site.post(w.staff, "transfer_new", b.pk, **data)
    assert page.status_code == 403 and "Only a manager can authorise" in words(page)
    assert "Tick the authorisation" in words(site.post(w.manager, "transfer_new", b.pk, **data))
    site.post(w.manager, "transfer_new", b.pk, **data, authorise_held="on", note="To the quarantine room")
    t = StockTransfer.objects.get()
    site.post(w.staff, "transfer_receive", t.pk, quantity="5", damaged="0")
    assert t.held_move and balance(b, w.linden).available == 0
    recalls.decide(w.manager, case, action="confirm", reason="Lab result")
    assert "can't be moved" in words(site.post(w.manager, "transfer_new", b.pk, **data, authorise_held="on", note="x"))
    assert StockTransfer.objects.count() == 1


@covers("FR-035", "NFR-S6")
def test_fr035_quarantine_release(w, b, site):
    r = stock.withhold(w.staff, b, location=w.georgetown, kind="quarantine", quantity=D(5), reason="Wet")
    good = {"action": "release", "quantity": "5", "reason": "Dry again", "evidence": "Inspection 12"}
    for user in (w.staff, w.clerk, w.officer, w.admin, w.executive, w.auditor):
        for _ in range(5):
            assert site.post(user, "restriction_decide", r.pk, **good).status_code == 403
    for field in ("reason", "evidence"):
        assert site.post(w.manager, "restriction_decide", r.pk, **{**good, field: ""}).status_code == 422
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    assert "can't be released" in words(site.post(w.manager, "restriction_decide", r.pk, **good))
    recalls.decide(w.manager, case, action="release", reason="Safe", evidence="Lab")
    assert fresh(r).remaining == 5
    assert "Inspection 12" in words(site.post(w.manager, "restriction_decide", r.pk, **good))
    assert balance(b, w.georgetown).available == 50


@covers("FR-036")
def test_fr036_take_three_off(w, b, site):
    assert site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-3", reason="").status_code == 422
    site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-3", reason="Broken in the aisle")
    stock.decide_adjustment(w.manager, StockAdjustment.objects.get(), approve=True)
    assert balance(b, w.georgetown).on_hand == 47


@covers("FR-037")
def test_fr037_every_value_on_every_line(w, b, site):
    stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(6), note="Restock")
    page = site.get(w.auditor, "report_table", "movements")
    line = rows(page)[-1]
    assert line[1:10] == ["Transfer sent", b.code, "A1", "Milk", "6", "cases", "Georgetown", "Linden", "Staff (staff)"]
    assert line[0].startswith(f"{timezone.localdate():%-d %b %Y}") and line[-1] == "Restock"


@covers("FR-038")
def test_fr038_balances_reconcile(w, b, site):
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D("10.5"))
    stock.receive_transfer(w.staff, t, quantity=D("10.5"))
    o = order(w.clerk, w.customer, w.linden, (w.milk, 4))
    orders.dispatch_order(w.clerk, o, [(o.lines.get().pk, b.pk, w.linden, D(4))])
    assert (balance(b, w.georgetown).on_hand, balance(b, w.linden).on_hand) == (D("39.5"), D("6.5"))
    page = site.get(w.staff, "reconciliation")
    assert page.context["problems"] == [] and page.context["movements"] == 4


@covers("FR-039")
def test_fr039_never_below_zero(w, b, site):
    before = StockMovement.objects.count()
    pages = [
        site.post(w.staff, "transfer_new", b.pk, source=w.georgetown.pk, destination=w.linden.pk, quantity="51"),
        site.post(w.staff, "adjustment_new", b.pk, location=w.georgetown.pk, change="-51", reason="x"),
        site.post(w.staff, "withhold", b.pk, location=w.georgetown.pk, kind="damaged", quantity="51", reason="x")]
    assert [p.status_code for p in pages] == [422, 422, 422] and all("50" in words(p) for p in pages)
    assert balance(b, w.georgetown).on_hand == 50 and StockMovement.objects.count() == before
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:  # the database refuses it as well
        c.execute("UPDATE stock_stockbalance SET on_hand = -1")


@covers("FR-040")
def test_fr040_repeats_count_once(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    tries = [
        (w.staff, reverse("receipt_new"), delivery(w, delivery_reference="DEL-9"), BatchReceipt, 2),
        (w.staff, reverse("transfer_new", args=[b.pk]), {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": "5"}, StockTransfer, 1),
        (w.staff, reverse("withhold", args=[b.pk]), {"location": w.georgetown.pk, "kind": "damaged", "quantity": "2", "reason": "x"}, StockRestriction, 1),
        (w.clerk, reverse("dispatch_new", args=[o.pk]), {pick_name(o, b, w.georgetown): "3"}, Dispatch, 1)]
    for user, url, data, model, count in tries:
        token = str(uuid.uuid4())
        site.post(user, url, token=token, **data)
        moves = StockMovement.objects.count()
        assert "already been recorded" in words(site.post(user, url, token=token, **data)), url
        assert model.objects.count() == count and StockMovement.objects.count() == moves


@covers("FR-041")
def test_fr041_history_is_oldest_first(w, b, site):
    stock.receive_transfer(w.staff, stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(5))
    stock.withhold(w.staff, b, location=w.linden, kind="damaged", quantity=D(1), reason="Torn")
    shown = list(site.get(w.staff, "batch_detail", b.pk).context["movements"])
    assert [m.type for m in shown] == ["receipt", "transfer_sent", "transfer_received", "withhold"]
    assert [m.at for m in shown] == sorted(m.at for m in shown) and len(shown) == StockMovement.objects.filter(batch=b).count()


# ---------------------------------------------------------------- SF-04 customers and orders

@covers("FR-042")
def test_fr042_a_saved_customer_is_found(w, site):
    text = words(site.post(w.clerk, "customer_new", name="Sunshine Grocery", contact_name="A. Buyer", phone="592-000-0606",
                           delivery_address="6 Fictional Road", is_active="on"))
    made = Customer.objects.get(name="Sunshine Grocery")
    assert made.code == f"CUST-{made.pk:03d}" and made.code in text and "6 Fictional Road" in text
    assert "Sunshine Grocery" in words(site.get(w.clerk, "customer_list", q="sunsh"))


def order_form(w, *lines, then="confirm", **changes):
    return {"customer": w.customer.pk, "location": w.georgetown.pk, "requested_date": today(7).isoformat(),
            "product": [p.pk for p, _ in lines], "quantity": [str(q) for _, q in lines], "then": then, **changes}


@covers("FR-043")
def test_fr043_an_order_keeps_all_five_parts(w, b, site):
    receive(w.staff, w.salt, w.supplier, w.georgetown, 9)
    text = words(site.post(w.clerk, "order_new", **order_form(w, (w.milk, 10), (w.salt, 4))))
    o = CustomerOrder.objects.get()
    for value in ("Palm Court", "MILK Milk", "SALT Salt", f"{today(7):%-d %b %Y}", "Pending"):
        assert value in text, value
    assert {x.product.sku: x.quantity for x in o.lines.all()} == {"MILK": 10, "SALT": 4}
    assert o.code in words(site.get(w.clerk, "customer_detail", w.customer.pk))


@covers("FR-044")
def test_fr044_six_of_ten_sent(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 6)
    line = rows(site.get(w.clerk, "order_detail", o.pk), "lines")[0]
    assert line[1:4] == ["10", "6", "4"]  # ordered, dispatched, outstanding


@covers("FR-045")
def test_fr045_order_numbers_are_unique(w, b, site):
    for _ in range(3):
        site.post(w.clerk, "order_new", **order_form(w, (w.milk, 1), then="draft"))
    last = CustomerOrder.objects.order_by("-pk").first()
    site.post(w.clerk, "order_delete", last.pk)
    site.post(w.clerk, "order_new", **order_form(w, (w.milk, 1), then="draft"))
    codes = [*CustomerOrder.objects.values_list("code", flat=True), last.code]
    assert len(codes) == len(set(codes)) == 4  # a deleted draft's number isn't used again
    with pytest.raises(DatabaseError), transaction.atomic():
        CustomerOrder.objects.filter(pk=CustomerOrder.objects.first().pk).update(code=CustomerOrder.objects.last().code)


@covers("FR-046")
def test_fr046_status_follows_dispatches(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    seen = [fresh(o).get_status_display()]
    for quantity in (6, 4):
        send(site, w.clerk, o, b, w.georgetown, quantity)
        seen.append(fresh(o).get_status_display())
    gone = order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
    site.post(w.clerk, "order_cancel", gone.pk, reason="x")
    assert [*seen, fresh(gone).get_status_display()] == ["Pending", "Partially dispatched", "Fully dispatched", "Cancelled"]


@covers("FR-047")
def test_fr047_only_confirming_reserves(w, b, site):
    site.post(w.clerk, "order_new", **order_form(w, (w.milk, 10), then="draft"))
    assert balance(b, w.georgetown).available == 50 and not StockReservation.objects.exists()
    site.post(w.clerk, "order_confirm", CustomerOrder.objects.get().pk)
    assert (balance(b, w.georgetown).reserved, balance(b, w.georgetown).available) == (10, 40)


@covers("FR-048")
def test_fr048_six_of_ten_reserved(w, site):
    receive(w.staff, w.milk, w.supplier, w.georgetown, 6)
    site.post(w.clerk, "order_new", **order_form(w, (w.milk, 10)))
    line = rows(site.get(w.clerk, "order_detail", CustomerOrder.objects.get().pk), "lines")[0]
    assert line[4:6] == ["6", "4"]  # reserved, unallocated


@covers("FR-049")
def test_fr049_no_double_reservation(w, b):
    first = order(w.clerk, w.customer, w.georgetown, (w.milk, 45))
    second = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    assert (first.lines.get().reserved, second.lines.get().reserved, second.lines.get().unallocated) == (45, 5, 5)
    assert balance(b, w.georgetown).reserved == 50


@covers("FR-050")
def test_fr050_only_dispatch_lowers_stock(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    assert balance(b, w.georgetown).on_hand == 50
    send(site, w.clerk, o, b, w.georgetown, 10)
    assert balance(b, w.georgetown).on_hand == 40


@covers("FR-051")
def test_fr051_reducing_and_cancelling_release(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    site.post(w.clerk, "line_quantity", o.lines.get().pk, quantity="4")
    assert balance(b, w.georgetown).available == 46
    site.post(w.clerk, "order_cancel", o.pk, reason="Closed")
    assert balance(b, w.georgetown).available == 50


@covers("FR-052")
def test_fr052_cancel_before_dispatch(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    assert "Cancelled" in words(site.post(w.clerk, "order_cancel", o.pk, reason="Closed"))
    assert fresh(o).status == "cancelled" and balance(b, w.georgetown).reserved == 0
    sent = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, sent, b, w.georgetown, 10)
    site.post(w.clerk, "order_cancel", sent.pk, reason="Too late")
    assert fresh(sent).status == "full"


@covers("FR-053", "Design 2 E7")
def test_fr053_a_dispatch_is_permanent(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 6)
    for name in ("order_delete", "order_cancel"):
        site.post(w.admin, name, o.pk, reason="x")
    assert site.post(w.clerk, "line_quantity", o.lines.get().pk, quantity="5").status_code == 422
    for sql in ("DELETE FROM orders_dispatch", "UPDATE orders_dispatchallocation SET quantity = 1", "DELETE FROM orders_dispatchallocation"):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as c:
            c.execute(sql)
    assert DispatchAllocation.objects.get().quantity == 6 and fresh(o).status == "partial"
    names = {p.name for p in get_resolver().url_patterns}
    assert not {n for n in names if n and n.startswith("dispatch") and ("edit" in n or "delete" in n)}


@covers("FR-054")
def test_fr054_returns_are_quarantined(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    send(site, w.clerk, o, b, w.georgetown, 10)
    site.post(w.staff, "return_new", DispatchAllocation.objects.get().pk, location=w.linden.pk, quantity="4", reason="Refused at the door")
    assert (balance(b, w.linden).on_hand, balance(b, w.linden).available) == (4, 0)
    r = StockRestriction.objects.get()
    release = {"action": "release", "quantity": "4", "reason": "Sealed", "evidence": "Inspected"}
    assert site.post(w.staff, "restriction_decide", r.pk, **release).status_code == 403
    site.post(w.manager, "restriction_decide", r.pk, **release)
    assert balance(b, w.linden).available == 4


@covers("FR-055")
def test_fr055_four_ways_to_find_an_order(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
    other = order(w.clerk, Customer.objects.create(name="Uno", phone="1", delivery_address="x"), w.georgetown, (w.milk, 1), confirm=False)
    CustomerOrder.objects.filter(pk=other.pk).update(requested_date=today(30))
    for user in (w.clerk, w.manager):
        for query in ({"q": "palm"}, {"q": o.code}, {"status": "pending"}, {"date": o.requested_date.isoformat()}):
            assert list(site.get(user, "orders", **query).context["page"]) == [o], query


# ---------------------------------------------------------------- SF-05 dispatch

@covers("FR-056")
def test_fr056_which_orders_can_be_dispatched(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    for quantity in (6, 4):  # pending, then partly dispatched
        send(site, w.clerk, o, b, w.georgetown, quantity)
    gone = order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
    orders.cancel_order(w.clerk, gone, "x")
    draft = order(w.clerk, w.customer, w.georgetown, (w.milk, 1), confirm=False)
    for refused, status in ((o, "Fully dispatched"), (gone, "Cancelled"), (draft, "Draft")):
        page = send(site, w.clerk, refused, b, w.georgetown, 1)
        assert page.status_code == 422 and status in words(page)
    assert Dispatch.objects.count() == 2


@covers("FR-057")
def test_fr057_what_was_really_sent_is_kept(w, site):
    soon = receive(w.staff, w.milk, w.supplier, w.georgetown, 10, code="SOON", expiry=today(40)).batch
    late = receive(w.staff, w.milk, w.supplier, w.linden, 10, code="LATE").batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    assert o.lines.get().reservations.get().batch == soon  # the suggestion
    text = words(send(site, w.clerk, o, late, w.linden, 8))
    a = DispatchAllocation.objects.get()
    assert (a.batch, a.location, a.quantity) == (late, w.linden, 8)
    assert late.code in text and "Linden 8" in text and soon.code not in text


@covers("FR-058")
def test_fr058_held_after_reservation(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    page = send(site, w.clerk, o, b, w.georgetown, 10)
    assert page.status_code == 422 and f"{b.code} (A1) is On hold" in words(page) and not Dispatch.objects.exists()


@covers("FR-059")
def test_fr059_earliest_expiry_then_earliest_received(w, site):
    made = [receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code=c, expiry=today(e), on=today(-r)).batch
            for c, e, r in (("late", 90, 9), ("soon-new", 30, 1), ("soon-old", 30, 5))]
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 12))
    offered = [x["batch"].supplier_code for x in site.get(w.clerk, "dispatch_new", o.pk).context["lines"][0].options]
    assert offered == ["soon-old", "soon-new", "late"]
    assert {r.batch.supplier_code: r.quantity for r in o.lines.get().reservations.all()} == {"soon-old": 5, "soon-new": 5, "late": 2}
    assert len(made) == 3


@covers("FR-060")
def test_fr060_first_in_first_out(w, site):
    for code, days in (("second", 4), ("first", 9), ("third", 1)):
        receive(w.staff, w.salt, w.supplier, w.georgetown, 5, code=code, on=today(-days))
    o = order(w.clerk, w.customer, w.georgetown, (w.salt, 6))
    offered = [x["batch"].supplier_code for x in site.get(w.clerk, "dispatch_new", o.pk).context["lines"][0].options]
    assert offered == ["first", "second", "third"]


@pytest.fixture
def four_bad(w):
    """One batch each: expired, past best before, held and recalled."""
    out = {}
    for name in ("Expired", "Past best before", "On hold", "Recalled"):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code=name[:6]).batch
        if name == "Expired":
            SupplierBatch.objects.filter(pk=batch.pk).update(expiry_date=today(-1))
        elif name == "Past best before":
            SupplierBatch.objects.filter(pk=batch.pk).update(best_before_date=today(-1))
        else:
            case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Suspect")
            if name == "Recalled":
                recalls.decide(w.manager, case, action="confirm", reason="Notice")
        out[name] = batch
    return out


@covers("FR-061")
def test_fr061_bad_batches_are_never_used(w, four_bad, site):
    good = receive(w.staff, w.milk, w.supplier, w.georgetown, 3, code="good").batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 20))
    assert [r.batch for r in o.lines.get().reservations.all()] == [good] and o.lines.get().unallocated == 17
    assert [x["batch"] for x in site.get(w.clerk, "dispatch_new", o.pk).context["lines"][0].options] == [good]
    for batch in four_bad.values():
        page = send(site, w.clerk, o, batch, w.georgetown, 1, mode="available")
        assert page.status_code == 422 and batch.code in words(page)
    assert not Dispatch.objects.exists()


@covers("FR-062")
def test_fr062_the_date_that_blocks_is_named(w, four_bad, site):
    receive(w.staff, w.milk, w.supplier, w.georgetown, 3, code="good")
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 3))
    for name, label in (("Expired", "expiry date"), ("Past best before", "best before date")):
        assert f"passed its {label} on {today(-1):%-d %b %Y}" in words(send(site, w.clerk, o, four_bad[name], w.georgetown, 1))


@covers("FR-063")
@pytest.mark.parametrize("field", ["expiry_date", "best_before_date"])
def test_fr063_the_order_joins_the_reallocation_list(w, b, site, field):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    assert o.code not in words(site.get(w.clerk, "orders", status="reallocate"))
    SupplierBatch.objects.filter(pk=b.pk).update(**{field: today(-1)})
    assert o.code in words(site.get(w.clerk, "orders", status="reallocate"))
    assert "Needs reallocation" in words(site.get(w.clerk, "order_detail", o.pk))


@covers("FR-064")
def test_fr064_six_from_a_location_with_five(w, site):
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 6))
    page = send(site, w.clerk, o, batch, w.georgetown, 6)
    assert page.status_code == 422 and "1 short" in words(page) and "Send what is available" in words(page)
    assert not Dispatch.objects.exists() and balance(batch, w.georgetown).on_hand == 5
    send(site, w.clerk, o, batch, w.georgetown, 6, mode="available")
    line = o.lines.get()
    assert (line.dispatched, line.outstanding, balance(batch, w.georgetown).on_hand) == (5, 1, 0)


# ---------------------------------------------------------------- SF-06 recalls

@covers("FR-065")
def test_fr065_any_staff_member_can_flag(w, site):
    for n, user in enumerate((w.staff, w.clerk, w.officer, w.manager, w.admin)):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code=f"F{n}").batch
        text = words(site.post(user, "flag", batch.pk, location=w.georgetown.pk, reason=f"Reason {n}"))
        case = RecallCase.objects.get(batch=batch)
        assert (case.location, case.reason, case.raised_by) == (w.georgetown, f"Reason {n}", user)
        assert batch.code in text and "Georgetown" in text and f"Reason {n}" in text


@covers("FR-066")
def test_fr066_two_locations_held_at_once(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Smell")
    assert [(x.on_hold, x.on_hand, x.available) for x in b.balances.order_by("location__name")] == [(True, 50, 0), (True, 30, 0)]
    assert RecallCase.objects.get().status == "suspected"  # held before anyone confirms


@covers("FR-067")
def test_fr067_every_attempt_is_refused(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    for user in (w.clerk, w.manager, w.admin):
        for extra in ({}, {"mode": "available"}):
            assert send(site, user, o, b, w.georgetown, 1, **extra).status_code == 422
    assert not Dispatch.objects.exists() and balance(b, w.georgetown).on_hand == 50


@covers("FR-068")
def test_fr068_who_raised_and_who_decided(w, b, site):
    site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Smell")
    case = RecallCase.objects.get()
    text = words(site.post(w.manager, "recall_decide", case.pk, action="confirm", reason="Supplier notice"))
    for value in ("Location of occurrence Georgetown", "Raised by Staff (staff)", "Confirm recall Supplier notice Manager (manager)"):
        assert value in text, value


@covers("FR-069")
def test_fr069_incomplete_flags_are_refused(w, b, site):
    assert site.post(w.staff, "flag", 999999, location=w.georgetown.pk, reason="x").status_code == 404
    for data, field in (({"location": "", "reason": "x"}, "location"), ({"location": w.georgetown.pk, "reason": "  "}, "reason"),
                        ({"location": w.linden.pk, "reason": "x"}, "location")):  # Linden never held it
        page = site.post(w.staff, "flag", b.pk, **data)
        assert page.status_code == 422 and list(page.context["form"].errors) == [field]
    assert not RecallCase.objects.exists() and fresh(b).status == "available"


@pytest.fixture
def linden_fails(w, monkeypatch):
    real = recalls._hold_location

    def broken(row):
        if row.location == w.linden:
            raise DatabaseError("lock wait timeout")
        real(row)

    monkeypatch.setattr(recalls, "_hold_location", broken)
    return lambda: monkeypatch.setattr(recalls, "_hold_location", real)


@covers("FR-070")
def test_fr070_a_failed_hold_needs_attention(w, b, site, linden_fails):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    text = words(site.post(w.staff, "flag", b.pk, location=w.georgetown.pk, reason="Smell"))
    assert "Pending attention" in text and "on hold at every location" not in text.split("Pending attention")[0]
    assert RecallCase.objects.get().status == "attention"
    assert "Pending attention" in words(site.get(w.manager, "dashboard"))


@covers("FR-071")
def test_fr071_reversal(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    recalls.decide(w.manager, case, action="confirm", reason="Supplier notice")
    good = {"reviewed": "on", "reason": "Wrong batch named", "evidence": "Supplier letter"}
    for user in (w.staff, w.clerk, w.officer, w.admin, w.executive, w.auditor):
        assert site.post(user, "recall_reverse", case.pk, **good).status_code == 403
    for missing in good:
        assert site.post(w.manager, "recall_reverse", case.pk, **{k: v for k, v in good.items() if k != missing}).status_code == 422
    assert fresh(b).status == "recalled"
    text = words(site.post(w.manager, "recall_reverse", case.pk, **good))
    assert "Confirm recall Supplier notice" in text and "Reverse recall Wrong batch named" in text
    assert fresh(b).sendable and {"recall_confirmed", "recall_reversed"} <= set(AuditEntry.objects.values_list("action", flat=True))


# ---------------------------------------------------------------- SF-07 trace

@covers("FR-072")
def test_fr072_find_a_batch_three_ways(w, b, site):
    receive(w.staff, w.salt, w.other_supplier, w.linden, 5, code="ZZ9")
    for q in ("Fresh Farms", "Milk", "MILK", "A1", b.code):
        assert list(site.get(w.officer, "batches", q=q).context["page"]) == [b], q


@covers("FR-073")
def test_fr073_batch_identity_and_stock(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.linden, 30)
    page = site.get(w.officer, "batch_trace", b.pk)
    assert all(x in words(page) for x in ("Fresh Farms Ltd.", "MILK Milk", b.code, "A1"))
    stock_rows = [(s["location"], s["on_hand"], s["status"]) for s in page.context["content"]["stock"]]
    assert stock_rows == [("Georgetown", "50", "Available"), ("Linden", "30", "Available")]


@covers("FR-074")
def test_fr074_movements_in_order_with_transfers(w, b, site):
    stock.receive_transfer(w.staff, stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(5))
    moves = site.get(w.officer, "batch_trace", b.pk).context["content"]["movements"]
    assert [(m["type"], m["quantity"], m["origin"], m["destination"]) for m in moves] == [
        ("Receipt", "50", "", "Georgetown"), ("Transfer sent", "5", "Georgetown", "Linden"), ("Transfer received", "5", "Georgetown", "Linden")]


def three_customers(w, batch):
    out = []
    for n, name in enumerate(("Uno", "Duo", "Trio"), 1):
        o = order(w.clerk, Customer.objects.create(name=name, phone=f"592-{n}", delivery_address="x"), w.georgetown, (w.milk, n * 2))
        orders.dispatch_order(w.clerk, o, [(o.lines.get().pk, batch.pk, w.georgetown, D(n))])
        out.append(o)
    return out


@covers("FR-075")
def test_fr075_three_known_customers(w, b, site):
    made = three_customers(w, b)
    table = rows(site.get(w.officer, "batch_trace", b.pk), "supplied")
    assert [(r[0].split(" ", 1)[1], r[2], r[5], r[7]) for r in table] == [
        (name, o.code, str(n), "Partially dispatched") for n, (name, o) in enumerate(zip(("Uno", "Duo", "Trio"), made), 1)]
    assert all(r[4].startswith(f"{timezone.localdate():%-d %b %Y}") for r in table)


@covers("FR-076")
def test_fr076_waiting_orders_are_not_supplied(w, b, site):
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 7))
    page = site.get(w.officer, "batch_trace", b.pk)
    assert page.context["content"]["supplied"] == []
    assert rows(page, "outstanding")[0][1:4:2] == [o.code, "7"] and o.code not in page.content.decode().split('id="supplied"')[1].split("</table>")[0]


@covers("FR-077")
def test_fr077_notes_come_back(w, b, site):
    site.post(w.officer, "note_add", b.pk, text="Called Uno Restaurant")
    text = words(site.get(w.manager, "batch_trace", b.pk))
    assert "Called Uno Restaurant" in text and "Officer (officer)" in text


@covers("FR-078")
def test_fr078_never_sent_but_withheld(w, b, site):
    stock.withhold(w.staff, b, location=w.georgetown, kind="quarantine", quantity=D(5), reason="Wet")
    recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    page = site.get(w.officer, "batch_trace", b.pk)
    assert "No customer has received this batch" in words(page) and page.context["missing"] == []
    assert rows(page, "remaining") == [["Georgetown", "50", "0", "5", "0", "On hold"]]


# ---------------------------------------------------------------- SF-08 reports and dashboard

@covers("FR-079")
def test_fr079_all_seven_parts(w, b, site):
    three_customers(w, b)
    page = site.post(w.officer, "report_generate", b.pk)
    text = words(page)
    for value in ("Fresh Farms Ltd.", "MILK Milk", b.code, "Uno", "Duo", "Trio", "Receipt"):
        assert value in text, value
    assert rows(page, "remaining")[0][:2] == ["Georgetown", "44"] and rows(page, "remaining")[0][-1] == "Available"
    assert len(rows(page, "supplied")) == 3 and len(rows(page, "movements")) == 4
    assert RecallReport.objects.get().completeness == "Complete"


@covers("FR-080")
def test_fr080_orders_to_reallocate_are_apart(w, b, site):
    three_customers(w, b)
    waiting = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    dashboard = site.get(w.manager, "dashboard")
    assert "Orders to reallocate" in words(dashboard) and waiting in dashboard.context["reallocate"]
    page = site.post(w.officer, "report_generate", b.pk)
    assert waiting.code in [r[1] for r in rows(page, "outstanding")] and waiting.code not in [r[2] for r in rows(page, "supplied")]


@covers("FR-081")
def test_fr081_review_then_confirm_only_if_it_matches(w, b, site):
    page = site.post(w.officer, "report_generate", b.pk)
    first = RecallReport.objects.get()
    assert "Review this report" in words(page) and first.status_label == "Draft"
    receive(w.staff, w.milk, w.supplier, w.georgetown, 1, ref="LATE")
    text = words(site.post(w.officer, "report_confirm", first.pk))
    assert "records have changed" in text and fresh(first).confirmed_at is None
    site.post(w.officer, "report_generate", b.pk)
    second = RecallReport.objects.exclude(pk=first.pk).get()
    site.post(w.officer, "report_confirm", second.pk)
    assert fresh(second).confirmed_by == w.officer and second.content["stock"][0]["on_hand"] == "51"


@covers("FR-082")
def test_fr082_the_pdf_opens(w, b, site):
    three_customers(w, b)
    report = recalls.generate_report(w.officer, b)
    response = site.get(w.officer, "report_pdf", report.pk)
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages).split())
    assert response["Content-Type"] == "application/pdf" and "attachment" in response["Content-Disposition"]
    assert all(x in text for x in (report.code, b.code, "Uno", "Duo", "Trio"))


@covers("FR-083")
def test_fr083_csv_columns_are_separate(w, b, site):
    three_customers(w, b)
    from reports.tables import REPORTS

    for key in REPORTS:
        response = site.get(w.manager, "report_table", key, format="csv")
        assert response.status_code == 200 and response.content.startswith(b"\xef\xbb\xbf"), key  # so Excel reads the characters correctly
        data = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        head = data.index([]) + 1
        assert len(data[head]) > 3 and {len(r) for r in data[head:]} == {len(data[head])}, key
    assert len(list(csv.reader(io.StringIO(site.get(w.manager, "report_table", "dispatches", format="csv").content.decode())))) == 9


@covers("FR-084")
def test_fr084_excel_workbooks_open(w, b, site):
    book = load_workbook(io.BytesIO(site.get(w.manager, "report_table", "stock", format="xlsx").content))
    values = list(book.active.iter_rows(values_only=True))
    assert values[5][0] == "Location" and values[6][0] == "Georgetown" and values[6][8] == 50


@covers("FR-085")
def test_fr085_who_when_and_how(w, b, site):
    site.post(w.officer, "report_generate", b.pk)
    recall, when = words(site.get(w.manager, "report_detail", RecallReport.objects.get().pk)), f"{timezone.localdate():%-d %b %Y}"
    assert "by Officer (officer)" in recall and when in recall and "Supplier batch code: A1" in recall
    listed = words(site.get(w.manager, "report_table", "stock", location=w.georgetown.pk))
    assert f"Generated: {when}" in listed and "Generated by: Manager (manager)" in listed and "Criteria: Location: Georgetown" in listed
    site.get(w.manager, "report_table", "stock", location=w.georgetown.pk, format="csv")
    entry = AuditEntry.objects.get(action="report_exported")
    assert entry.user == w.manager and "Georgetown" in entry.detail


@covers("FR-086")
def test_fr086_missing_records_are_named(w, site):
    batch = SupplierBatch.objects.create(supplier=w.supplier, product=w.milk, supplier_code="OLD")
    page = site.post(w.officer, "report_generate", batch.pk)
    assert "This report is incomplete" in words(page)
    assert [m.split(":")[0] for m in RecallReport.objects.get().missing] == ["Receipts", "Movement history", "Batch details"]


@covers("FR-087")
def test_fr087_failed_exports_say_so(w, b, site, monkeypatch):
    report = recalls.generate_report(w.officer, b)
    monkeypatch.setattr("recalls.views.render_pdf", lambda *a: 1 / 0)
    monkeypatch.setattr("reports.views.to_csv", lambda *a: 1 / 0)
    monkeypatch.setattr("reports.views.to_xlsx", lambda *a: 1 / 0)
    site.client.force_login(w.officer)
    for url in (reverse("report_pdf", args=[report.pk]), reverse("report_table", args=["stock"]) + "?format=csv",
                reverse("report_table", args=["stock"]) + "?format=xlsx"):
        page = site.client.get(url, follow=True)
        assert "couldn't be created" in words(page) and "Content-Disposition" not in page
    assert not AuditEntry.objects.filter(action="report_exported").exists() and AuditEntry.objects.filter(action="export_failed").count() == 3


# ---------------------------------------------------------------- SF-09 access and history

@covers("FR-088")
@pytest.mark.parametrize("role", Role.values)
def test_fr088_any_role_for_a_location(w, site, role):
    site.post(w.admin, "user_new", username=f"new-{role}", full_name="New Person", role=role, locations=[w.linden.pk],
              is_active="on", password="first-login-55")
    user = User.objects.get(username=f"new-{role}")
    assert user.role == role and user.works_at(w.linden) and not user.works_at(w.georgetown)
    text = words(site.get(w.admin, "user_detail", user.pk))
    assert Role(role).label in text and "Linden" in text


@covers("FR-089")
def test_fr089_everything_needs_a_login(w, client):
    for pattern in get_resolver().url_patterns:
        if pattern.name in ("login", None):
            continue
        args = [("stock" if name == "key" else 1) for name in pattern.pattern.converters]
        url = reverse(pattern.name, args=args)
        for method in (client.get, client.post):
            response = method(url)
            assert response.status_code == 302 and response.url.startswith("/login/"), url
    assert client.post("/login/", {"username": "staff", "password": "correct-horse-7"}).url == "/"


@covers("FR-090")
def test_fr090_writes_outside_the_role_are_refused(w, b, site):
    """Sends every kind of change directly, not only by opening its form."""
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    case = recalls.flag_batch(w.staff, receive(w.staff, w.salt, w.supplier, w.georgetown, 5).batch, location=w.georgetown, reason="x")
    report, note = recalls.generate_report(w.officer, b), recalls.add_note(w.officer, b, "n")
    everyone = {"staff", "clerk", "officer", "manager", "admin", "executive", "auditor"}
    stock_team, order_team, recall_team = {"staff", "manager", "admin"}, {"clerk", "manager", "admin"}, {"officer", "manager", "admin"}
    writes = [
        ("receipt_new", [], stock_team), ("transfer_new", [b.pk], stock_team), ("adjustment_new", [b.pk], stock_team), ("withhold", [b.pk], stock_team),
        ("order_new", [], order_team), ("order_confirm", [o.pk], order_team), ("order_cancel", [o.pk], order_team), ("order_delete", [o.pk], order_team),
        ("order_reallocate", [o.pk], order_team), ("dispatch_new", [o.pk], order_team), ("line_quantity", [o.lines.get().pk], order_team),
        ("flag", [b.pk], everyone - {"executive", "auditor"}), ("recall_decide", [case.pk], {"manager"}), ("recall_reverse", [case.pk], {"manager"}),
        ("batch_dates", [b.pk], {"manager"}), ("note_add", [b.pk], recall_team), ("report_generate", [b.pk], recall_team),
        ("report_confirm", [report.pk], recall_team), ("report_archive", [report.pk], recall_team), ("note_archive", [note.pk], recall_team),
        ("product_new", [], {"manager", "admin"}), ("customer_new", [], order_team), ("user_new", [], {"admin"}),
        ("user_grant", [w.auditor.pk], {"manager", "admin"}), ("user_unlock", [w.staff.pk], {"admin"})]
    moves = StockMovement.objects.count()
    for name, args, allowed in writes:
        for role in everyone - allowed:
            assert site.post(getattr(w, role), name, *args).status_code == 403, (name, role)
    assert StockMovement.objects.count() == moves and fresh(o).status == "pending" and fresh(case).status == "suspected"


@covers("FR-091")
def test_fr091_contact_details_stay_private(w, b, site):
    """Looks for the phone number on every page an unauthorised person can open."""
    phone = w.customer.phone
    three_customers(w, b)
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 5))
    d = orders.dispatch_order(w.clerk, o, [(o.lines.get().pk, b.pk, w.georgetown, D(5))])
    site.post(w.manager, "customer_edit", w.customer.pk, name="Palm Court", phone="592-999-1111", delivery_address="2 Fictional St", is_active="on")
    report = recalls.generate_report(w.officer, b)
    pages = [("customer_detail", [w.customer.pk]), ("customer_list", []), ("orders", []), ("order_detail", [o.pk]), ("dispatch_detail", [d.pk]),
             ("report_detail", [report.pk]), ("history", []), ("report_table", ["customers"]), ("report_table", ["history"]), ("batch_trace", [b.pk])]
    User.objects.filter(pk=w.staff.pk).update(extra_permissions=["trace.view", "reports.view"])  # even with a trace permission
    for user in (fresh(w.staff), w.executive, w.auditor):
        for name, args in pages:
            for query in ({}, {"format": "csv"}):
                text = site.get(user, name, *args, **query).content.decode(errors="replace")
                assert phone not in text and "592-999-1111" not in text and "Fictional St" not in text, (user, name)
        pdf = site.get(user, "report_pdf", report.pk).content
        assert "592-999-1111" not in " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    for user in (w.clerk, w.officer, w.manager, w.admin):
        assert "592-999-1111" in words(site.get(user, "customer_detail", w.customer.pk))


@covers("FR-092")
def test_fr092_manager_decisions(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    other = receive(w.staff, w.salt, w.supplier, w.georgetown, 10).batch
    t = stock.receive_transfer(w.staff, stock.send_transfer(w.staff, other, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(4))
    tries = [("recall_decide", case.pk, {"action": "confirm", "reason": "x"}),
             ("recall_decide", case.pk, {"action": "release", "reason": "x", "evidence": "y"}),
             ("transfer_resolve", t.pk, {"resolution": "lost", "reason": "x"})]
    for user in (w.staff, w.clerk, w.officer, w.admin, w.executive, w.auditor):
        for name, pk, data in tries:
            assert site.post(user, name, pk, **data).status_code == 403
    assert fresh(case).status == "suspected" and fresh(t).status == "discrepancy"
    from accounts.permissions import GRANTABLE, MANAGER_ONLY

    assert not MANAGER_ONLY & set(GRANTABLE)  # an administrator can't hand these out one by one
    User.objects.filter(pk=w.staff.pk).update(extra_permissions=["recalls.decide"])
    assert site.post(fresh(w.staff), *tries[1][:2], **tries[1][2]).status_code == 403
    site.post(w.manager, *tries[1][:2], **tries[1][2])
    site.post(w.manager, *tries[2][:2], **tries[2][2])
    assert fresh(case).status == "released" and fresh(t).status == "completed"


@covers("FR-093")
def test_fr093_refusals_are_clear(w, b, site):
    text = words(site.post(w.staff, "order_new"))
    assert "You can't do this" in text and "Your role (Warehouse staff) isn't allowed to create, confirm, change or cancel orders" in text
    linden_only = make_user("linden", "warehouse", w.linden)
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(1))
    back = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(1))
    StockTransfer.objects.filter(pk=back.pk).update(destination=w.georgetown)
    assert site.get(linden_only, "transfer_receive", t.pk).status_code == 200
    assert "You aren't assigned to Georgetown" in words(site.get(linden_only, "transfer_receive", back.pk))


@covers("FR-094")
def test_fr094_old_and_new_values(w, site):
    site.post(w.clerk, "customer_edit", w.customer.pk, name="Palm Court", phone="592-000-0002", delivery_address="1 Fictional St", is_active="on")
    entry = AuditEntry.objects.get(action="customer_updated")
    assert entry.changes == {"phone": ["592-000-0001", "592-000-0002"]} and entry.user == w.clerk and entry.at.date()
    text = words(site.get(w.manager, "history", action="customer_updated"))
    assert "phone: 592-000-0001 → 592-000-0002" in text and "clerk" in text and f"{timezone.localdate():%-d %b %Y}" in text


@covers("FR-095")
def test_fr095_a_manager_reviews_their_location(w, b, site):
    receive(w.staff, w.milk, w.supplier, w.linden, 5)
    local = make_user("local", "manager", w.linden)
    seen = {e.location for e in site.get(local, "history").context["page"]} - {None}
    assert seen == {w.linden}
    assert "Georgetown" not in site.get(local, "report_table", "history", format="csv").content.decode()
    assert {w.linden, w.georgetown} <= {e.location for e in site.get(w.manager, "history").context["page"]}
    assert site.get(w.staff, "history").status_code == 403


@covers("FR-096")
def test_fr096_history_cannot_change(w, b, site):
    entry = AuditEntry.objects.first()
    for attempt in (entry.save, entry.delete, AuditEntry.objects.all().delete, lambda: AuditEntry.objects.update(detail="x")):
        with pytest.raises((PermissionError, DatabaseError)), transaction.atomic():
            attempt()
    before = AuditEntry.objects.count()
    for user in (w.manager, w.admin):
        for method in (site.client.post, site.client.put, site.client.delete):
            site.client.force_login(user)
            method(reverse("history"), {"delete": entry.pk})
    assert AuditEntry.objects.count() == before
    assert not [p.name for p in get_resolver().url_patterns if p.name and p.name.startswith("history_")]

