import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import connection
from django.utils import timezone

from accounts.models import User
from catalog.models import Customer, Location, Product, Supplier
from core import triggers
from stock import services as stock

FAR = date(2027, 12, 31)


@pytest.fixture(autouse=True)
def fast_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def make_user(name, role, *locations, **kwargs):
    user = User.objects.create_user(name, password="correct-horse-7", full_name=name.title(), role=role, **kwargs)
    user.locations.set(locations)
    return user


@pytest.fixture
def w(db):
    return build_world()


def build_world():
    """Two warehouses, one supplier, one dated and one undated product, one user per role."""
    x = SimpleNamespace()
    x.georgetown = Location.objects.create(name="Georgetown")
    x.linden = Location.objects.create(name="Linden")
    x.supplier = Supplier.objects.create(name="Fresh Farms Ltd.")
    x.other_supplier = Supplier.objects.create(name="Valley Wholesale")
    x.milk = Product.objects.create(sku="MILK", name="Milk", unit="cases")
    x.salt = Product.objects.create(sku="SALT", name="Salt", unit="bags", expiry_required=False)
    x.customer = Customer.objects.create(name="Palm Court", phone="592-000-0001", delivery_address="1 Fictional St")
    x.staff = make_user("staff", "warehouse")
    x.clerk = make_user("clerk", "dispatch")
    x.officer = make_user("officer", "recall")
    x.manager = make_user("manager", "manager")
    x.admin = make_user("admin", "admin")
    x.executive = make_user("executive", "executive")
    x.auditor = make_user("auditor", "auditor")
    return x


def receive(user, product, supplier, location, quantity, code="A1", expiry=FAR, ref=None, on=None, **kwargs):
    return stock.receive(
        user, supplier=supplier, product=product, supplier_code=code, location=location, quantity=Decimal(str(quantity)),
        unit=product.unit, received_on=on or timezone.localdate(), delivery_reference=ref or f"DEL-{uuid.uuid4().hex[:8]}",
        expiry_date=expiry if product.expiry_required else None, **kwargs)


def balance(batch, location):
    row = batch.balances.filter(location=location).select_related("batch", "location").first()
    return row


def order(user, customer, location, *lines, confirm=True):
    from orders import services as orders

    draft = orders.save_draft(user, None, customer=customer, location=location,
                              requested_date=timezone.localdate() + timedelta(days=7),
                              lines=[(p, Decimal(str(q))) for p, q in lines])
    return orders.confirm_order(user, draft) if confirm else draft


@pytest.fixture
def post(client):
    """Submit a form the way a browser does, with a fresh request number."""

    def send(user, url, data=None, token=None, **kwargs):
        if user is not None:
            client.force_login(user)
        return client.post(url, {"token": token or str(uuid.uuid4()), **(data or {})}, **kwargs)

    return send


@pytest.fixture
def site(client):
    from tests.site import Site

    return Site(client)


@pytest.fixture
def committed(transactional_db):
    """For tests that need real commits. The append-only triggers would block the clean-up, so lift them for that."""
    triggers.install(connection)
    yield
    triggers.remove(connection)




# ---------------------------------------------------------------- which test proves which requirement

_proof = {}


def pytest_runtest_logreport(report):
    for key in getattr(report, "covers", ()):
        if report.when == "call" or report.failed:
            _proof.setdefault(key, {})[report.nodeid] = report.passed


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    outcome.get_result().covers = [key for mark in item.iter_markers("covers") for key in mark.args]


def pytest_sessionfinish(session):
    """Leaves the evidence for tests/matrix.py, which writes docs/requirements-tested.md."""
    import json
    import os

    if path := os.environ.get("PROOF"):
        with open(path, "w") as out:
            json.dump(_proof, out, indent=1)
