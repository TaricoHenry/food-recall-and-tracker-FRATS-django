"""What each person can reach, and how the pages behave."""

import csv
import io
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import User
from catalog.models import Customer, Product, Supplier
from core.models import AuditEntry
from orders import services as orders
from recalls import services as recalls
from recalls.models import InvestigationNote, RecallReport
from reports.tables import REPORTS
from stock import services as stock
from stock.models import StockBalance, StockTransfer
from tests.conftest import balance, make_user, order, receive

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def busy(w):
    """One of everything, so each page has something to show."""
    w.batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50, code="00742").batch
    w.order = order(w.clerk, w.customer, w.georgetown, (w.milk, 10))
    w.dispatch = orders.dispatch_order(w.clerk, w.order, [(w.order.lines.get().pk, w.batch.pk, w.georgetown, D(4))])
    w.allocation = w.dispatch.allocations.get()
    w.draft = order(w.clerk, w.customer, w.georgetown, (w.milk, 1), confirm=False)
    w.transfer = stock.send_transfer(w.staff, w.batch, source=w.georgetown, destination=w.linden, quantity=D(5))
    w.short = stock.receive_transfer(w.staff, stock.send_transfer(
        w.staff, w.batch, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(4))
    w.adjustment = stock.request_adjustment(w.staff, w.batch, location=w.georgetown, change=D(-1), reason="Count")
    w.restriction = stock.withhold(w.staff, w.batch, location=w.georgetown, kind="damaged", quantity=D(1), reason="Torn")
    w.case = recalls.flag_batch(w.staff, w.batch, location=w.georgetown, reason="Smell")
    w.note = recalls.add_note(w.officer, w.batch, "Called the supplier")
    w.report = recalls.generate_report(w.officer, w.batch)
    return w


def everything(w):
    b, u = w.batch.pk, reverse
    ok = {"staff", "clerk", "officer", "manager", "admin", "executive", "auditor"}
    edit = {"manager", "admin"}
    viewers = ok - {"staff", "clerk"}
    floor, desk, recall = {"staff", *edit}, {"clerk", *edit}, {"officer", *edit}
    return [
        *[(u(n), ok) for n in ("dashboard", "stock", "batches", "transfers", "adjustments", "restrictions", "reconciliation", "orders",
                               "dispatches", "recalls", "product_list", "supplier_list", "location_list", "customer_list")],
        (u("batch_detail", args=[b]), ok), (u("receipt_detail", args=[w.batch.receipts.get().pk]), ok),
        (u("transfer_detail", args=[w.transfer.pk]), ok), (u("adjustment_detail", args=[w.adjustment.pk]), ok),
        (u("restriction_detail", args=[w.restriction.pk]), ok), (u("order_detail", args=[w.order.pk]), ok),
        (u("dispatch_detail", args=[w.dispatch.pk]), ok), (u("recall_detail", args=[w.case.pk]), ok),
        (u("product_detail", args=[w.milk.pk]), ok), (u("supplier_detail", args=[w.supplier.pk]), ok),
        (u("customer_detail", args=[w.customer.pk]), ok),
        (u("product_new"), edit), (u("supplier_edit", args=[w.supplier.pk]), edit), (u("location_new"), edit),
        (u("customer_new"), edit | {"clerk"}),
        (u("receipt_new"), floor), (u("transfer_new", args=[b]), floor),
        (u("transfer_receive", args=[w.transfer.pk]), floor), (u("transfer_resolve", args=[w.short.pk]), {"manager"}),
        (u("adjustment_new", args=[b]), floor), (u("withhold", args=[b]), floor),
        (u("restriction_decide", args=[w.restriction.pk]), {"manager"}), (u("batch_dates", args=[b]), {"manager"}),
        (u("order_new"), desk), (u("order_edit", args=[w.draft.pk]), desk),
        (u("order_cancel", args=[w.draft.pk]), desk), (u("dispatch_new", args=[w.order.pk]), desk),
        (u("line_quantity", args=[w.order.lines.get().pk]), desk),
        (u("return_new", args=[w.allocation.pk]), floor | desk),
        (u("flag", args=[b]), {"staff", "clerk", "officer", "manager", "admin"}),
        (u("recall_decide", args=[w.case.pk]), {"manager"}), (u("recall_reverse", args=[w.case.pk]), {"manager"}),
        (u("batch_trace", args=[b]), recall), (u("order_trace", args=[w.order.pk]), recall), (u("note_archive", args=[w.note.pk]), recall),
        (u("recall_reports"), viewers), (u("report_detail", args=[w.report.pk]), viewers),
        (u("report_archive", args=[w.report.pk]), recall), (u("archive"), {"admin", "auditor"}),
        (u("reports"), viewers), *[(u("report_table", args=[k]), viewers) for k in (
            "stock", "expiring", "movements", "receipts", "orders", "dispatches", "withheld", "discrepancies", "adjustments", "recalls",
            "products", "suppliers", "customers")], (u("saved_new", args=["stock"]), viewers), (u("report_table", args=["history"]), {"manager", "admin", "auditor"}),
        (u("report_table", args=["denied"]), {"manager", "admin", "auditor"}), (u("history"), {"manager", "admin", "auditor"}),
        (u("users"), edit), (u("user_new"), {"admin"}), (u("user_detail", args=[w.staff.pk]), edit),
        (u("user_edit", args=[w.staff.pk]), {"admin"}),
    ]


@pytest.mark.parametrize("name", ["staff", "clerk", "officer", "manager", "admin", "executive", "auditor"])
def test_every_page_for_every_role(busy, client, name):  # FR-089 to FR-093
    client.force_login(getattr(busy, name))
    for url, allowed in everything(busy):
        assert client.get(url).status_code == (200 if name in allowed else 403), f"{name} {url}"


def test_login_is_needed_everywhere(busy, client):
    for url, _ in everything(busy):
        response = client.get(url)
        assert response.status_code == 302 and response.url.startswith("/login/"), url


def test_refusals_are_explained_and_recorded(busy, client):  # FR-093, NFR-SEC3
    client.force_login(busy.staff)
    response = client.get(reverse("recall_decide", args=[busy.case.pk]))
    assert "isn&#x27;t allowed to confirm a recall" in response.content.decode()
    assert AuditEntry.objects.filter(action="access_denied", user=busy.staff).count() == 1
    client.force_login(busy.admin)
    assert "confirm a recall" in client.get(reverse("report_table", args=["denied"])).content.decode()


def test_customer_contact_is_hidden_from_warehouse_staff(busy, client):  # FR-091
    url = reverse("customer_detail", args=[busy.customer.pk])
    client.force_login(busy.staff)
    assert "592-000-0001" not in client.get(url).content.decode()
    client.force_login(busy.manager)
    assert "592-000-0001" in client.get(url).content.decode()
    client.force_login(busy.executive)
    assert "592-000-0001" not in client.get(reverse("report_detail", args=[busy.report.pk])).content.decode()


def test_double_submit_counts_once(w, post):  # FR-040
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch
    data = {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": 5}
    token, url = str(uuid.uuid4()), reverse("transfer_new", args=[batch.pk])
    post(w.staff, url, data, token=token)
    again = post(w.staff, url, data, token=token, follow=True)
    assert "already been recorded" in again.content.decode()
    assert StockTransfer.objects.count() == 1 and balance(batch, w.georgetown).on_hand == 45


def test_missing_receipt_fields_are_named(w, post):  # FR-021
    response = post(w.staff, reverse("receipt_new"), {"received_on": ""})
    assert set(response.context["form"].errors) >= {
        "supplier", "product", "supplier_code", "received_on", "quantity", "unit", "location"}


def test_duplicate_sku_shows_the_existing_product(w, post):  # FR-001, FR-006
    response = post(w.manager, reverse("product_new"), {"sku": "MILK", "name": "Other", "unit": "x"})
    assert response.status_code == 422 and "MILK Milk" in response.content.decode() and Product.objects.count() == 2


def test_used_records_cannot_be_deleted_but_can_be_inactive(w, post, client):  # FR-005, FR-007, FR-008, FR-094
    receive(w.staff, w.milk, w.supplier, w.georgetown, 5)
    code = w.supplier.code
    assert "can&#x27;t be deleted" in post(w.manager, reverse("supplier_delete", args=[w.supplier.pk]), follow=True).content.decode()
    assert Supplier.objects.filter(pk=w.supplier.pk).exists()
    post(w.manager, reverse("supplier_edit", args=[w.supplier.pk]), {"name": "Renamed", "phone": "592-111-1111"})
    w.supplier.refresh_from_db()
    assert (w.supplier.code, w.supplier.name, w.supplier.is_active) == (code, "Renamed", False)
    client.force_login(w.staff)
    assert w.supplier not in client.get(reverse("receipt_new")).context["form"].fields["supplier"].queryset
    assert AuditEntry.objects.get(action="supplier_updated").changes["phone"] == ["", "592-111-1111"]
    post(w.manager, reverse("supplier_delete", args=[w.other_supplier.pk]))
    assert not Supplier.objects.filter(pk=w.other_supplier.pk).exists()


def test_changed_customer_phone_shows_old_and_new(w, post, client):  # FR-094
    post(w.manager, reverse("customer_edit", args=[w.customer.pk]), {
        "name": w.customer.name, "phone": "592-999", "delivery_address": "x", "is_active": "on"})
    html = client.get(reverse("history")).content.decode()
    assert "592-000-0001" in html and "592-999" in html


def test_search_finds_a_batch_by_each_part(busy, client):  # FR-010, FR-072
    client.force_login(busy.officer)
    for q in ("Fresh Farms", "milk", "00742", busy.batch.code, "fresh 0074"):
        assert busy.batch in client.get(reverse("batches"), {"q": q}).context["page"].object_list, q
    assert "No matching batch" in client.get(reverse("batches"), {"q": "zzz"}).content.decode()


def test_order_search(busy, client):  # FR-055
    client.force_login(busy.clerk)
    for query in ({"q": "Palm"}, {"q": busy.order.code}, {"status": "partial"}, {"date": busy.order.requested_date.isoformat()}):
        assert busy.order in client.get(reverse("orders"), query).context["page"].object_list, query
    assert client.get(reverse("orders"), {"date": "nonsense"}).status_code == 200


def test_location_limits(w, post, client):  # FR-088, FR-095
    local = make_user("linden-staff", "warehouse", w.linden)
    local_manager = make_user("linden-manager", "manager", w.linden)
    data = {"supplier": w.supplier.pk, "product": w.salt.pk, "supplier_code": "S", "quantity": 5, "unit": "bags",
            "received_on": timezone.localdate(), "delivery_reference": "R"}
    assert post(local, reverse("receipt_new"), {**data, "location": w.georgetown.pk}).status_code == 422
    assert post(local, reverse("receipt_new"), {**data, "location": w.linden.pk}).status_code == 302
    receive(w.staff, w.milk, w.supplier, w.georgetown, 5)
    client.force_login(local_manager)
    places = {e.location for e in client.get(reverse("history")).context["page"]}
    assert w.linden in places and w.georgetown not in places


def test_lockout_after_five_failures(w, client):  # NFR-SEC1
    url, good = reverse("login"), {"username": "staff", "password": "correct-horse-7"}
    for _ in range(5):
        client.post(url, {"username": "staff", "password": "wrong"})
    assert client.post(url, good).status_code == 200
    User.objects.filter(username="staff").update(locked_until=timezone.now() + timedelta(minutes=5))  # 10 minutes later
    assert client.post(url, good).status_code == 200
    User.objects.filter(username="staff").update(locked_until=timezone.now() - timedelta(seconds=1))
    assert client.post(url, good).status_code == 302


def test_session_ends_after_twenty_idle_minutes(w, client):  # NFR-SEC2
    client.force_login(w.staff)
    client.get("/")
    assert client.session.get_expiry_age() == 1200
    session = client.session
    from django.contrib.sessions.models import Session

    Session.objects.filter(pk=session.session_key).update(expire_date=timezone.now() - timedelta(seconds=1))
    assert client.get("/").url.startswith("/login/")


def test_new_user_must_change_password_and_grants_work(w, post, client):
    post(w.admin, reverse("user_new"), {"username": "newbie", "full_name": "New", "role": "warehouse", "is_active": "on", "password": "first-login-55"})
    user = User.objects.get(username="newbie")
    client.force_login(user)
    assert client.get("/").url == reverse("password_change")
    user.must_change_password = False
    user.save()
    assert client.get(reverse("product_new")).status_code == 403
    post(w.manager, reverse("user_grant", args=[user.pk]))
    client.force_login(user)
    assert client.get(reverse("product_new")).status_code == 200  # FR-009


def test_exports(busy, client):  # FR-083, FR-084, FR-085, FR-012
    client.force_login(busy.manager)
    Customer.objects.filter(pk=busy.customer.pk).update(name="=HYPERLINK(1)")
    for key in REPORTS:
        url = reverse("report_table", args=[key])
        text = client.get(url, {"format": "csv"}).content.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        assert rows[1][0] == "Generated" and "manager" in rows[2][1] and rows[3][0] == "Criteria"
        head = rows.index([], 1) + 1
        assert all(len(r) == len(rows[head]) for r in rows[head:])
        book = load_workbook(io.BytesIO(client.get(url, {"format": "xlsx"}).content))
        cells = [c for r in book.active.iter_rows() for c in r]
        assert not any(c.data_type == "f" for c in cells)
        if key == "stock":
            assert '"=""00742"""' in text and "00742" in [c.value for c in cells]
        if key == "dispatches":
            assert "'=HYPERLINK(1)" in text


def test_failed_export_never_claims_success(busy, client, monkeypatch):  # FR-087
    client.force_login(busy.manager)
    monkeypatch.setattr("reports.views.to_csv", lambda *a: 1 / 0)
    response = client.get(reverse("report_table", args=["stock"]), {"format": "csv"}, follow=True)
    assert "couldn&#x27;t be created" in response.content.decode()
    assert AuditEntry.objects.filter(action="export_failed").exists()


def test_deleted_reports_and_notes_stay_in_the_archive(busy, post, client):  # NFR-S5
    post(busy.manager, reverse("report_archive", args=[busy.report.pk]), {"reason": "Duplicate"})
    post(busy.manager, reverse("note_archive", args=[busy.note.pk]), {"reason": "Wrong batch"})
    assert RecallReport.objects.count() == 1 and InvestigationNote.objects.count() == 1
    assert busy.report.code not in [r.code for r in client.get(reverse("recall_reports")).context["page"]]
    for person in (busy.admin, busy.auditor):
        client.force_login(person)
        html = client.get(reverse("archive")).content.decode()
        assert busy.report.code in html and "Called the supplier" in html
        assert client.get(reverse("report_detail", args=[busy.report.pk])).status_code == 200


def test_dispatch_page_offers_the_available_part(w, post):  # FR-064
    batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 5).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 6))
    name, url = f"q-{o.lines.get().pk}-{batch.pk}-{w.georgetown.pk}", reverse("dispatch_new", args=[o.pk])
    refused = post(w.clerk, url, {name: "6"})
    assert refused.status_code == 422 and "Send what is available" in refused.content.decode()
    assert AuditEntry.objects.filter(action="dispatch_refused").count() == 1
    assert post(w.clerk, url, {name: "6", "mode": "available"}).status_code == 302
    assert post(w.clerk, url, {name: "-1"}).status_code == 422


def test_dashboard_lists_what_is_waiting(busy, client):
    client.force_login(busy.manager)
    labels = " ".join(x[1] for x in client.get("/").context["waiting"])
    for text in ("suspected issues", "discrepancies", "adjustments", "withheld", "reallocate"):
        assert text in labels


def test_pdf_tables_stay_on_the_page(busy):
    from django.template.loader import render_to_string
    from weasyprint import HTML

    html = render_to_string("recalls/report_pdf.html", {
        "report": busy.report, "content": busy.report.content, "contacts": True, "exported_by": busy.manager, "exported_at": timezone.now()})
    assert "a.m." not in html and "p.m." not in html

    def boxes(box):
        yield box
        for child in getattr(box, "children", ()):
            yield from boxes(child)

    for page in HTML(string=html).render().pages:
        body = page._page_box
        edge = body.content_box_x() + body.width + 0.5
        cells = [b for b in boxes(body) if b.element_tag in ("td", "th")]
        assert cells and max(c.position_x + c.margin_width() for c in cells) <= edge
