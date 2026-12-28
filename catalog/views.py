from django.contrib import messages
from django.db import transaction
from django.db.models import ProtectedError, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.permissions import demand
from core.audit import record, record_change, snapshot
from core.web import paged
from stock.models import SupplierBatch
from stock.services import refresh_status

from .forms import CustomerForm, LocationForm, ProductForm, SupplierForm
from .models import Customer, Location, Product, Supplier

KINDS = {
    "product": (Product, ProductForm, ["sku", "name"], "Products"),
    "supplier": (Supplier, SupplierForm, ["name", "code"], "Suppliers"),
    "location": (Location, LocationForm, ["name", "code"], "Locations"),
    "customer": (Customer, CustomerForm, ["name", "code"], "Customers"),
}


def _kind(kind):
    if kind not in KINDS:
        raise Http404
    return KINDS[kind]


def _may_edit(user, kind):
    return user.can("records.edit") or (kind == "customer" and user.can("customers.edit"))


def _demand_edit(user, kind):
    if not _may_edit(user, kind):
        demand(user, "customers.edit" if kind == "customer" else "records.edit")


def record_list(request, kind):
    demand(request.user, "records.view")
    model, _, search, title = _kind(kind)
    rows, q, show = model.objects.all(), request.GET.get("q", "").strip(), request.GET.get("show", "active")
    if q:
        condition = Q()
        for field in search:
            condition |= Q(**{f"{field}__icontains": q})
        rows = rows.filter(condition)
    if show != "all":
        rows = rows.active()
    return render(request, f"catalog/{kind}s.html", {
        "title": title, "kind": kind, "page": paged(request, rows), "q": q, "show": show,
        "may_edit": _may_edit(request.user, kind)})


def record_detail(request, kind, pk):
    demand(request.user, "records.view")
    model, _, _, title = _kind(kind)
    obj = get_object_or_404(model, pk=pk)
    context = {"title": obj.name, "obj": obj, "kind": kind, "list_title": title, "may_edit": _may_edit(request.user, kind)}
    if kind in ("product", "supplier"):
        context["batches"] = (obj.batches.select_related("product", "supplier")
                              .annotate(total=Sum("balances__on_hand")).order_by("-id")[:100])
    elif kind == "location":
        return redirect(f"{reverse('stock')}?location={obj.pk}")
    else:
        context["orders"] = obj.orders.select_related("location")[:50]
    return render(request, f"catalog/{kind}.html", context)


def record_form(request, kind, pk=None):
    _demand_edit(request.user, kind)
    model, form_class, _, title = _kind(kind)
    obj = get_object_or_404(model, pk=pk) if pk else None
    before = snapshot(obj) if obj else {}
    form = form_class(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            if pk:
                record_change(request.user, f"{kind}_updated", saved, before)
            else:
                record(request.user, f"{kind}_created", saved, changes=snapshot(saved))
            if kind == "product" and pk and saved.expiry_required and "expiry_required" in form.changed_data:
                for batch in SupplierBatch.objects.select_for_update().filter(product=saved, expiry_date=None):
                    batch.inspection_hold = True
                    batch.save(update_fields=["inspection_hold"])
                    refresh_status(batch, request.user, "This product now needs an expiry date")
        messages.success(request, f"{saved} saved.")
        return redirect("location_list" if kind == "location" else saved)
    return render(request, "form.html", {
        "form": form, "title": f"Edit {obj}" if obj else f"New {model._meta.verbose_name}", "submit": "Save",
        "existing": getattr(form, "existing", None),
        "back": reverse("location_list") if kind == "location" else obj.get_absolute_url() if obj else reverse(f"{kind}_list"),
    }, status=422 if request.method == "POST" else 200)


@require_POST
def record_delete(request, kind, pk):
    """Only records nothing refers to can go. Others can be made inactive (FR-008)."""
    _demand_edit(request.user, kind)
    model, *_ = _kind(kind)
    obj = get_object_or_404(model, pk=pk)
    try:
        with transaction.atomic():
            record(request.user, f"{kind}_deleted", obj, changes=snapshot(obj))
            obj.delete()
    except ProtectedError:
        messages.error(request, f"{obj} is used by other records, so it can't be deleted. Make it inactive instead.")
        return redirect(f"{kind}_edit", pk=pk)
    messages.success(request, f"{obj} deleted.")
    return redirect(f"{kind}_list")
