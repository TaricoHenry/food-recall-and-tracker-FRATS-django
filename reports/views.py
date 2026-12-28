import logging
from datetime import timedelta
from itertools import islice
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import demand
from catalog.models import Location
from core.audit import record, snapshot
from core.forms import DATE
from orders.models import CustomerOrder
from orders.services import needing_reallocation
from recalls.models import RecallCase
from stock.models import StockAdjustment, StockBalance, StockRestriction, StockTransfer, SupplierBatch

from .exports import to_csv, to_xlsx
from .models import SavedReport
from .tables import REPORTS

log = logging.getLogger(__name__)
SCREEN_ROWS = 200


class FilterForm(forms.Form):
    location = forms.ModelChoiceField(Location.objects.all(), required=False, empty_label="Every location")
    start = forms.DateField(label="From", required=False, widget=DATE())
    end = forms.DateField(label="To", required=False, widget=DATE())
    days = forms.IntegerField(label="Days ahead", required=False, min_value=0, max_value=3650, initial=30)

    def __init__(self, *args, use, **kwargs):
        super().__init__(*args, **kwargs)
        if "location" not in use:
            del self.fields["location"]
        if "dates" not in use:
            del self.fields["start"], self.fields["end"]
        if "days" not in use:
            del self.fields["days"]


def reports(request):
    demand(request.user, "reports.view")
    saved = [s for s in SavedReport.objects.filter(Q(owner=request.user) | Q(shared=True)).select_related("owner") if may_open(request.user, s)]
    for s in saved:
        s.title, s.editable = REPORTS[s.key][0], may_change(request.user, s)
    return render(request, "reports/reports.html", {
        "title": "Reports", "saved": saved, "reports": [(k, r[0], r[1]) for k, r in REPORTS.items() if request.user.can(r[4])]})


# ---------------------------------------------------------------- saved reports

def may_open(user, saved):
    return saved.key in REPORTS and user.can(REPORTS[saved.key][4]) and (saved.shared or saved.owner_id == user.pk)


def may_change(user, saved):
    return saved.owner_id == user.pk or user.can("users.manage")


def _saved(request, pk, change=False):
    demand(request.user, "reports.view")
    saved = get_object_or_404(SavedReport.objects.select_related("owner"), pk=pk)
    if not may_open(request.user, saved):
        raise PermissionDenied("This saved report belongs to someone else and isn't shared with you.")
    if change and not may_change(request.user, saved):
        raise PermissionDenied(f"Only {saved.owner} or an administrator can change this saved report.")
    return saved


def saved_open(request, pk):
    saved = _saved(request, pk)
    query = urlencode(saved.filters)
    return redirect(reverse("report_table", args=[saved.key]) + (f"?{query}" if query else ""))


class SavedForm(FilterForm):
    name = forms.CharField(max_length=120)
    shared = forms.BooleanField(required=False, label="Share it with everyone who can open this report")
    field_order = ["name", "location", "start", "end", "days", "shared"]


def saved_form(request, key=None, pk=None):
    demand(request.user, "reports.view")
    saved = _saved(request, pk, change=True) if pk else None
    key = saved.key if saved else key
    if key not in REPORTS:
        raise Http404
    title, _, _, use, permission = REPORTS[key]
    demand(request.user, permission)
    initial = {"name": saved.name, "shared": saved.shared, **saved.filters} if saved else {"name": title, **request.GET.dict()}
    form = SavedForm(request.POST or None, use=use, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        owner = saved.owner if saved else request.user
        if SavedReport.objects.filter(owner=owner, name=data["name"]).exclude(pk=pk).exists():
            form.add_error("name", "You already have a saved report with this name.")
        else:
            with transaction.atomic():
                before = snapshot(saved) if saved else {}
                saved = saved or SavedReport(owner=owner, key=key)
                saved.name, saved.shared = data["name"], data["shared"]
                saved.filters = {k: v.pk if hasattr(v, "pk") else v if isinstance(v, int) else v.isoformat()
                                 for k, v in data.items() if k in ("location", "start", "end", "days") and v not in (None, "")}
                saved.save()
                record(request.user, "saved_report_changed" if pk else "saved_report_created", saved,
                       changes={k: [before.get(k), v] for k, v in snapshot(saved).items() if k in ("name", "filters") and before.get(k) != v})
            messages.success(request, f"{saved} saved.")
            return redirect("reports")
    return render(request, "form.html", {
        "form": form, "title": f"Change {saved}" if saved else f"Save the {title.lower()} report", "submit": "Save report",
        "intro": "It keeps these choices and shows current records each time it is opened.", "back": reverse("reports")},
        status=422 if request.method == "POST" else 200)


@require_POST
def saved_delete(request, pk):
    saved = _saved(request, pk, change=True)
    with transaction.atomic():
        record(request.user, "saved_report_deleted", saved, changes={"report": saved.key, "filters": str(saved.filters)})
        saved.delete()
    messages.success(request, f"{saved} deleted.")
    return redirect("reports")


def report_table(request, key):
    if key not in REPORTS:
        raise Http404
    title, about, build, use, permission = REPORTS[key]
    demand(request.user, permission)
    form = FilterForm(request.GET or None, use=use)
    filters = {"location": None, "start": None, "end": None, "days": None, "user": request.user}
    if form.is_bound:
        if not form.is_valid():
            return render(request, "reports/table.html", {"title": title, "about": about, "form": form, "key": key}, status=422)
        filters.update(form.cleaned_data)
    criteria = [f"{form.fields[k].label or k.capitalize()}: {v}" for k, v in filters.items() if v and k in form.fields]
    now = timezone.localtime()
    meta = [[f"{title} report"], ["Generated", now.strftime("%-d %b %Y, %-I:%M %p")], ["Generated by", str(request.user)],
            ["Criteria", "; ".join(criteria) or "None (all records)"]]
    kind = request.GET.get("format")
    if kind in ("csv", "xlsx"):
        try:
            columns, rows = build(filters)
            body = to_csv(meta, columns, rows) if kind == "csv" else to_xlsx(title, meta, columns, rows)
        except Exception:
            log.exception("Export of %s failed", key)
            record(request.user, "export_failed", detail=f"{title} ({kind})")
            text = "The file couldn't be created. Nothing was saved. Try again."
            if request.headers.get("X-Requested-With") == "fetch":
                return JsonResponse({"error": text}, status=500)
            messages.error(request, text)
            return redirect("report_table", key=key)
        record(request.user, "report_exported", detail=f"{title} ({kind}). {'; '.join(criteria)}")
        types = {"csv": "text/csv; charset=utf-8", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
        return HttpResponse(body, content_type=types[kind], headers={
            "Content-Disposition": f'attachment; filename="fdirt-{key}-{now:%Y-%m-%d}.{kind}"'})
    columns, rows = build(filters)
    shown = list(islice(iter(rows), SCREEN_ROWS + 1))
    params = request.GET.copy()
    params.pop("format", None)
    return render(request, "reports/table.html", {
        "title": title, "about": about, "form": form, "key": key, "columns": columns, "rows": shown[:SCREEN_ROWS],
        "more": len(shown) > SCREEN_ROWS, "query": params.urlencode(), "meta": meta})


def dashboard(request):
    user, today = request.user, timezone.localdate()
    reallocate = needing_reallocation().select_related("customer", "location").order_by("requested_date")
    soon = (StockBalance.objects.filter(on_hand__gt=0, batch__expiry_date__lte=today + timedelta(days=30))
            .select_related("batch__product", "location").order_by("batch__expiry_date", "id"))
    cases = RecallCase.objects.filter(status__in=RecallCase.UNDECIDED).select_related("batch__product", "location")
    orders = {r["status"]: r["n"] for r in CustomerOrder.objects.order_by().values("status").annotate(n=Count("id"))}
    batches = SupplierBatch.objects.aggregate(
        held=Count("id", filter=Q(status="on_hold")), recalled=Count("id", filter=Q(status="recalled")),
        inspect=Count("id", filter=Q(inspection_hold=True)))
    transfers = StockTransfer.objects.aggregate(
        moving=Count("id", filter=Q(status="in_transit")), wrong=Count("id", filter=Q(status="discrepancy")))
    waiting = [
        (cases.count(), "suspected issues to decide", reverse("recalls") + "?status=open", "bad"),
        (batches["inspect"], "batches missing an expiry date", reverse("batches") + "?status=inspection", "warn"),
        (transfers["wrong"], "transfer discrepancies to resolve", reverse("transfers") + "?status=discrepancy", "warn"),
        (StockAdjustment.objects.filter(status="pending").count(), "adjustments to approve", reverse("adjustments") + "?status=pending", "warn"),
        (StockRestriction.objects.filter(remaining__gt=0).count(), "withheld stock records to decide", reverse("restrictions"), "warn"),
        (reallocate.count(), "orders to reallocate", reverse("orders") + "?status=reallocate", "warn"),
    ]
    return render(request, "dashboard.html", {
        "title": f"Hello, {user.full_name or user.username}", "waiting": [w for w in waiting if w[0]],
        "figures": [
            ("Pending orders", orders.get("pending", 0), reverse("orders") + "?status=pending"),
            ("Partly dispatched", orders.get("partial", 0), reverse("orders") + "?status=partial"),
            ("Transfers in transit", transfers["moving"], reverse("transfers") + "?status=in_transit"),
            ("Batches on hold", batches["held"], reverse("batches") + "?status=on_hold"),
            ("Batches recalled", batches["recalled"], reverse("batches") + "?status=recalled")],
        "reallocate": reallocate[:8], "soon": soon[:8], "cases": cases[:8], "today": today})
