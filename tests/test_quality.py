"""Safety, security and correctness targets (NFR-S, NFR-SEC, NFR-Q), and the parts beyond the numbered requirements."""

import time
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import AuditEntry
from orders import services as orders
from orders.models import CustomerOrder, Dispatch, DispatchAllocation, StockReservation
from recalls import services as recalls
from recalls.models import InvestigationNote, RecallReport
from reports.models import SavedReport
from stock import services as stock
from stock.models import StockMovement, StockRestriction
from tests.conftest import balance, make_user, order, receive
from tests.site import covers, rows, words
from tests.test_requirements import fresh, order_form, send, today

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def b(w):
    return receive(w.staff, w.milk, w.supplier, w.georgetown, 50).batch


def twenty_bad(w):
    """10 held and 10 recalled batches, each with an order that had reserved it."""
    out = []
    for n in range(20):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 2, code=f"bad-{n}", expiry=today(100 + n)).batch
        o = order(w.clerk, w.customer, w.georgetown, (w.milk, 2))
        out.append((batch, o))
    for n, (batch, _) in enumerate(out):
        case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Suspect")
        if n % 2:
            recalls.decide(w.manager, case, action="confirm", reason="Confirmed")
    return [(batch, o, "Recalled" if n % 2 else "On hold") for n, (batch, o) in enumerate(out)]


@covers("NFR-S1")
def test_nfr_s1_twenty_bad_twenty_good(w, site):
    for batch, o, _ in twenty_bad(w):
        assert send(site, w.clerk, o, batch, w.georgetown, 2).status_code == 422
    assert not Dispatch.objects.exists()
    for n in range(20):
        good = receive(w.staff, w.milk, w.supplier, w.georgetown, 1, code=f"good-{n}").batch
        o = order(w.clerk, w.customer, w.georgetown, (w.milk, 1))
        send(site, w.clerk, o, good, w.georgetown, 1)
        assert fresh(o).status == "full"


@covers("NFR-S2", "NFR-S3")
def test_nfr_s2_s3_eighty_attempts(w, site):
    """20 bad batches, each tried twice as an allocation and twice as a dispatch: repeated clicks and direct requests."""
    refusals = 0
    bad = twenty_bad(w)
    new = CustomerOrder.objects.count()
    for batch, o, status in bad:
        token = str(uuid.uuid4())
        for _ in range(2):  # the same button pressed twice
            page = send(site, w.clerk, o, batch, w.georgetown, 1, token=token)
            assert page.status_code == 422 and f"{batch} is {status}" in words(page)
            refusals += 1
        for _ in range(2):
            page = site.post(w.clerk, "order_new", **order_form(w, (w.milk, 1)))
            assert page.status_code == 422 and f"{batch} is {status}" in words(page)
            refusals += 1
    assert refusals == 80 and not Dispatch.objects.exists() and CustomerOrder.objects.count() == new
    assert not StockMovement.objects.filter(type="dispatch").exists()
    assert StockReservation.objects.filter(quantity__gt=0).exclude(line__order__in=[o for _, o, _ in bad]).count() == 0


@covers("NFR-S4")
def test_nfr_s4_fifteen_seeded_recalls(w, site):
    """The right stock and orders, shown within 5 seconds of confirming."""
    receive(w.staff, w.salt, w.supplier, w.georgetown, 100)
    for n in range(15):
        batch = receive(w.staff, w.milk, w.supplier, w.georgetown, 40, code=f"R{n}", expiry=today(60 + n)).batch
        if n % 3 == 0:
            stock.receive_transfer(w.staff, stock.send_transfer(w.staff, batch, source=w.georgetown, destination=w.linden, quantity=D(5)), quantity=D(5))
        expected = set()
        for k in range(n % 4):
            o = order(w.clerk, w.customer, w.georgetown, (w.milk, k + 1), (w.salt, 1))
            orders.dispatch_order(w.clerk, o, [(o.lines.get(product=w.milk).pk, batch.pk, w.georgetown, D(k + 1))])
            expected.add((o.code, str(k + 1)))
        case = recalls.flag_batch(w.staff, batch, location=w.georgetown, reason="Seeded")
        start = time.perf_counter()
        site.post(w.manager, "recall_decide", case.pk, action="confirm", reason="Seeded")
        page = site.get(w.manager, "batch_trace", batch.pk)
        assert time.perf_counter() - start < 5
        assert {(r[2], r[5]) for r in rows(page, "supplied") if len(r) > 5} == expected
        left = 40 - sum(int(q) for _, q in expected)
        shown = {r[0]: int(r[1]) for r in rows(page, "remaining")}
        assert shown == ({"Georgetown": left - 5, "Linden": 5} if n % 3 == 0 else {"Georgetown": left})


@covers("NFR-S5")
def test_nfr_s5_deleted_evidence(w, b, site):
    """Everyone who may delete tries it, then an administrator and an auditor find it all."""
    texts = []
    for user in (w.officer, w.manager, w.admin):
        report, note = recalls.generate_report(w.officer, b), recalls.add_note(w.officer, b, f"Note for {user.username}")
        assert site.post(user, "report_archive", report.pk, reason="").status_code == 422
        site.post(user, "report_archive", report.pk, reason=f"Report gone by {user.username}")
        site.post(user, "note_archive", note.pk, reason="Not needed")
        texts += [report.code, note.text, f"Report gone by {user.username}"]
    for user in (w.staff, w.clerk, w.executive, w.auditor):
        assert site.post(user, "report_archive", report.pk, reason="x").status_code == 403
    assert "Note for" not in words(site.get(w.officer, "batch_trace", b.pk)).split("Investigation notes")[-1]
    for user in (w.admin, w.auditor):
        text = words(site.get(user, "archive"))
        assert all(t in text for t in texts)
        assert b.code in words(site.get(user, "report_detail", report.pk))
    assert RecallReport.objects.count() == 3 and InvestigationNote.objects.count() == 3


@covers("NFR-SEC1")
def test_nfr_sec1_lockout(w, client):
    url, good, bad = "/login/", {"username": "staff", "password": "correct-horse-7"}, {"username": "staff", "password": "wrong"}
    for _ in range(4):
        client.post(url, bad)
    assert client.post(url, good).status_code == 302  # four failures and a success start the count again
    client.post(reverse("logout"))
    for _ in range(5):
        client.post(url, bad)
    left = User.objects.get(username="staff").locked_until - timezone.now()
    assert timedelta(minutes=14, seconds=50) < left <= timedelta(minutes=15)
    assert "locked" in words(client.post(url, good)) and client.get("/").status_code == 302
    User.objects.filter(username="staff").update(locked_until=timezone.now() - timedelta(seconds=1))
    assert client.post(url, good).status_code == 302
    assert AuditEntry.objects.filter(action="account_locked").count() == 1


@covers("NFR-SEC2")
def test_nfr_sec2_idle_sessions_end(w, client):
    client.force_login(w.staff)
    client.get("/")
    row = Session.objects.get(pk=client.session.session_key)
    assert timedelta(minutes=19, seconds=50) < row.expire_date - timezone.now() <= timedelta(minutes=20)
    Session.objects.filter(pk=row.pk).update(expire_date=timezone.now() + timedelta(minutes=1))
    client.get("/")  # working in the 19th minute starts the 20 minutes again
    assert Session.objects.get(pk=row.pk).expire_date - timezone.now() > timedelta(minutes=19)
    Session.objects.filter(pk=row.pk).update(expire_date=timezone.now() - timedelta(seconds=1))
    assert client.get("/stock/").url.startswith("/login/")


@covers("NFR-SEC3")
def test_nfr_sec3_every_refusal_is_listed(w, b, site):
    case = recalls.flag_batch(w.staff, b, location=w.georgetown, reason="Smell")
    data = {"source": w.georgetown.pk, "destination": w.linden.pk, "quantity": "1"}
    tries = [(w.staff, "recall_decide", [case.pk], {}), (w.clerk, "receipt_new", [], {}), (w.auditor, "user_new", [], {}),
             (w.staff, "transfer_new", [b.pk], data), (w.executive, "history", [], {})]
    for user, name, args, extra in tries:
        assert site.post(user, name, *args, **extra).status_code == 403
    listed = rows(site.get(w.manager, "report_table", "denied"))
    assert len(listed) == len(tries)
    for (user, name, args, _), line in zip(tries, sorted(listed, key=lambda r: r[0])):
        assert any(user.username in r[1] and reverse(name, args=args) in " ".join(r) for r in listed), line


@covers("NFR-SEC4")
def test_nfr_sec4_an_administrator_cannot_change_history(w, b, site):
    entry = AuditEntry.objects.order_by("id").first()
    before = AuditEntry.objects.filter(pk=entry.pk).values().get()
    site.client.force_login(w.admin)
    for url in (f"/history/{entry.pk}/", f"/history/{entry.pk}/edit/", f"/history/{entry.pk}/delete/"):
        assert site.client.post(url, {"detail": "x"}).status_code == 404
    for attempt in (lambda: setattr(entry, "detail", "x") or entry.save(), entry.delete,
                    lambda: AuditEntry.objects.filter(pk=entry.pk).update(detail="x")):
        with pytest.raises((PermissionError, DatabaseError)), transaction.atomic():
            attempt()
    assert AuditEntry.objects.filter(pk=entry.pk).values().get() == before


@covers("NFR-Q1")
def test_nfr_q1_every_movement_across_two_warehouses(w, site):
    """Works the answer out by hand, then compares stock, report and trace with it."""
    b = receive(w.staff, w.milk, w.supplier, w.georgetown, 100).batch                                       # G 100
    receive(w.staff, w.milk, w.supplier, w.linden, 40)                                                      # L 40
    t = stock.send_transfer(w.staff, b, source=w.georgetown, destination=w.linden, quantity=D(20))          # G 80
    stock.resolve_transfer(w.manager, stock.receive_transfer(w.staff, t, quantity=D(17), damaged=D(1)),     # L 57, 1 of it damaged
                           resolution="lost", reason="3 missing")
    for change in ("-5", "2.5"):                                                                            # G 77.5
        a = stock.request_adjustment(w.staff, b, location=w.georgetown, change=D(change), reason="Count")
        stock.decide_adjustment(w.manager, a, approve=True)
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 30))
    orders.dispatch_order(w.clerk, o, [(o.lines.get().pk, b.pk, w.georgetown, D(30))])                      # G 47.5
    orders.record_return(w.staff, DispatchAllocation.objects.get(), location=w.linden, quantity=D(6), reason="Dented")  # L 63, 6 more held
    r = stock.withhold(w.staff, b, location=w.georgetown, kind="quarantine", quantity=D(7), reason="Wet")
    stock.decide_restriction(w.manager, r, action="release", quantity=D(3), reason="Dry", evidence="Seen")
    stock.decide_restriction(w.manager, fresh(r), action="supplier", quantity=D(4), reason="Bad", evidence="Seen")  # G 43.5
    stock.decide_restriction(w.manager, StockRestriction.objects.get(kind="damaged"), action="dispose", quantity=D(1), reason="Bad", evidence="Seen")  # L 62
    g, l = balance(b, w.georgetown), balance(b, w.linden)
    assert (g.on_hand, g.available, l.on_hand, l.available) == (D("43.5"), D("43.5"), 62, 56)
    assert site.get(w.staff, "reconciliation").context["problems"] == []
    listed = {r[0]: r[8] for r in rows(site.get(w.manager, "report_table", "stock"))}
    assert listed == {"Georgetown": "43.5", "Linden": "62"}
    assert {r[0]: r[1] for r in rows(site.get(w.officer, "batch_trace", b.pk), "remaining")} == listed


# ---------------------------------------------------------------- reports for every area, built, saved, reopened

def test_saved_reports(w, b, site):
    """Build, review, save and export reports for each feature (SF-08 purpose)."""
    receive(w.staff, w.salt, w.supplier, w.linden, 5)
    save = reverse("saved_new", args=["stock"])
    site.post(w.executive, save, name="Georgetown stock", location=w.georgetown.pk, shared="on")
    saved = SavedReport.objects.get()
    assert "Georgetown stock" in words(site.get(w.manager, "reports"))
    page = site.get(w.manager, "saved_open", saved.pk)
    assert "SALT" not in words(site.get(w.manager, page.url)) and "Milk" in words(site.get(w.manager, page.url))
    receive(w.staff, w.milk, w.supplier, w.georgetown, 7)  # opening it again shows today's figures
    assert rows(site.get(w.manager, page.url))[0][8] == "57"
    assert site.post(w.executive, save, name="Georgetown stock").status_code == 422
    assert site.post(w.manager, "saved_edit", saved.pk, name="Mine now").status_code == 403
    site.post(w.executive, "saved_edit", saved.pk, name="Private", location=w.linden.pk)
    assert site.get(w.manager, "saved_open", saved.pk).status_code == 403 and "Private" not in words(site.get(w.manager, "reports"))
    assert site.post(w.staff, save, name="x").status_code == 403
    site.post(w.manager, reverse("saved_new", args=["denied"]), name="Refusals", shared="on")
    assert "Refusals" not in words(site.get(w.executive, "reports"))  # sharing never opens a report someone may not see
    site.post(w.executive, "saved_delete", saved.pk)
    assert not SavedReport.objects.filter(pk=saved.pk).exists()


def test_saving_a_report_checks_who_may_open_it(w, site):
    assert site.post(w.executive, reverse("saved_new", args=["history"]), name="x").status_code == 403
    assert site.post(w.manager, reverse("saved_new", args=["nonsense"]), name="x").status_code == 404
    assert not SavedReport.objects.exists()


def test_alerts_follow_the_location(w, b, site):
    local = make_user("lindenboss", "manager", w.linden)
    stock.request_adjustment(w.staff, b, location=w.georgetown, change=D(-1), reason="Count")
    assert site.get(w.manager, "stock").context["alerts"]["adjustments"] == 1
    assert site.get(local, "stock").context["alerts"]["adjustments"] == 0


def test_backward_trace_names_every_source(w, site):
    first = receive(w.staff, w.milk, w.supplier, w.georgetown, 5, code="A1", expiry=today(30)).batch
    second = receive(w.staff, w.milk, w.other_supplier, w.georgetown, 5, code="B1", expiry=today(60)).batch
    o = order(w.clerk, w.customer, w.georgetown, (w.milk, 8))
    orders.dispatch_order(w.clerk, o, [(o.lines.get().pk, first.pk, w.georgetown, D(5)), (o.lines.get().pk, second.pk, w.georgetown, D(3))])
    table = rows(site.get(w.officer, "order_trace", o.pk), "sources")
    assert [(r[2], r[3].split()[0]) for r in table] == [("5", first.code), ("3", second.code)]
    assert "Valley Wholesale" in table[1][5] and site.get(w.staff, "order_trace", o.pk).status_code == 403
