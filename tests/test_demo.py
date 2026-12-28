import pytest
from django.core.management import CommandError, call_command

from django.utils import timezone

from orders.services import needing_reallocation
from stock.models import StockMovement
from stock.services import reconcile


@pytest.mark.django_db
def test_demo_data_loads_once_and_reconciles(settings, client):
    settings.DEMO_PASSWORD = "demo-only-55"
    call_command("seed_demo", verbosity=0)
    assert reconcile() == [] and needing_reallocation().count() == 2
    assert client.post("/login/", {"username": "manager", "password": "demo-only-55"}).status_code == 302
    assert client.get("/").status_code == 200
    first = StockMovement.objects.earliest("at")
    assert (timezone.now() - first.at).days >= 25  # the history is spread over a month, not stamped with the load time
    page = client.get(first.batch.get_absolute_url()).content.decode()
    assert "a.m." not in page and "p.m." not in page
    with pytest.raises(CommandError):
        call_command("seed_demo", verbosity=0)


@pytest.mark.django_db
def test_first_administrator_can_set_up_an_empty_system(client, monkeypatch):
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", "first-admin-55")
    call_command("createsuperuser", interactive=False, username="first", full_name="First Admin", verbosity=0)
    assert client.post("/login/", {"username": "first", "password": "first-admin-55"}).status_code == 302
    for page in ("/", "/users/new/", "/locations/new/", "/products/new/"):
        assert client.get(page).status_code == 200, page
