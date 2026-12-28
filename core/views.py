from datetime import date

from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from accounts.models import User
from accounts.permissions import demand
from catalog.models import Customer, Location

from .audit import record
from .models import AuditEntry


CONTACT_FIELDS = {str(Customer._meta.get_field(f).verbose_name)
                  for f in ("contact_name", "phone", "email", "delivery_address", "delivery_notes")}


def permission_denied(request, exception=None):
    """Every refused action is recorded (NFR-SEC3), then explained (FR-093)."""
    message = str(exception) or "You aren't allowed to do this."
    if request.user.is_authenticated:
        record(request.user, "access_denied", detail=f"{request.method} {request.path[:200]}: {message}")
    return render(request, "message.html", {"title": "You can't do this", "message": message}, status=403)


def csrf_failure(request, reason=""):
    return render(request, "message.html", {
        "title": "This page has expired",
        "message": "Nothing was saved. Go back, reload the page and try again."}, status=403)


def not_found(request, exception=None):
    return render(request, "message.html", {"title": "Not found", "message": "There is no record at this address."}, status=404)


def server_error(request):
    return render(request, "error.html", {"saving": request.method == "POST"}, status=500)


def history(request):
    demand(request.user, "audit.view")
    rows = AuditEntry.objects.select_related("location")
    limited = request.user.location_ids
    if limited:  # a manager for one location sees that location's history (FR-095)
        rows = rows.filter(Q(location__in=limited) | Q(location=None))
    q = request.GET.get("q", "").strip()
    if q:
        rows = rows.filter(Q(object_label__icontains=q) | Q(username__icontains=q) | Q(detail__icontains=q))
    for param, field in (("action", "action"), ("location", "location_id"), ("user", "user_id")):
        if value := request.GET.get(param):
            if param == "action" or value.isdigit():
                rows = rows.filter(**{field: value})
    if value := request.GET.get("from"):
        try:
            rows = rows.filter(at__date__gte=date.fromisoformat(value))
        except ValueError:
            pass
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    private = set() if request.user.can("customers.contact") else CONTACT_FIELDS
    for entry in page:
        entry.lines = []
        if private and entry.object_type == "customer":  # the change is listed, its contact details aren't (FR-091)
            entry.changes = {k: "hidden, your role doesn't include customer contact details" if k in private else v
                             for k, v in entry.changes.items()}
        for name, value in entry.changes.items():
            if isinstance(value, list) and len(value) == 2 and not name.startswith(("lines", "held", "hold", "missing")):
                entry.lines.append((name, value[0], value[1], True))
            else:
                entry.lines.append((name, None, ", ".join(map(str, value)) if isinstance(value, list) else value, False))
    return render(request, "history.html", {
        "title": "System history", "page": page, "q": q,
        "actions": AuditEntry.objects.order_by("action").values_list("action", flat=True).distinct(),
        "locations": Location.objects.all(), "users": User.objects.all()})
