from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.permissions import demand
from catalog.models import Location, Product
from core.audit import record
from core.errors import AlreadyRecorded, RuleError
from core.forms import user_locations
from core.web import action_page, already_recorded, button_action, once, paged
from stock.services import eligible_balances, show

from . import forms, services
from .models import CustomerOrder, Dispatch, DispatchAllocation, OrderLine


def orders(request):
    demand(request.user, "orders.view")
    rows = CustomerOrder.objects.select_related("customer", "location")
    q, status = request.GET.get("q", "").strip(), request.GET.get("status", "")
    if q:
        rows = rows.filter(Q(code__icontains=q) | Q(customer__name__icontains=q) | Q(customer__code=q))
    if status in CustomerOrder.Status.values:
        rows = rows.filter(status=status)
    elif status == "reallocate":
        rows = rows.filter(pk__in=services.needing_reallocation().values("pk"))
    try:
        if value := request.GET.get("date"):
            day = date.fromisoformat(value)
            rows = rows.filter(Q(requested_date=day) | Q(created_at__date=day))
    except ValueError:
        messages.error(request, "That date isn't valid.")
    page = paged(request, rows.annotate(ordered=Sum("lines__quantity"), sent=Sum("lines__dispatched"), held=Sum("lines__reserved")).order_by("-id"))
    flagged = set(services.needing_reallocation().filter(pk__in=[o.pk for o in page]).values_list("pk", flat=True))
    for order in page:
        order.flagged = order.pk in flagged
    return render(request, "orders/orders.html", {
        "title": "Orders", "page": page, "q": q, "status": status, "statuses": CustomerOrder.Status.choices})


def order_form(request, pk=None):
    demand(request.user, "orders.edit")
    order = get_object_or_404(CustomerOrder, pk=pk) if pk else None
    if order and order.status != "draft":
        messages.error(request, "Only a draft can be rewritten. Change the quantities below instead.")
        return redirect(order)
    initial = {"customer": request.GET.get("customer")}
    if order:
        initial = {"customer": order.customer_id, "location": order.location_id, "requested_date": order.requested_date,
                   "notes": order.notes, "rows": [(x.product_id, show(x.quantity).replace(",", "")) for x in order.lines.all()]}
    confirm = request.POST.get("then") == "confirm"

    def perform(data):
        saved = services.save_draft(request.user, order, **data)
        return services.confirm_order(request.user, saved) if confirm else saved

    return action_page(
        request, forms.OrderForm, perform, action="order", title=f"Edit {order}" if order else "New order",
        template="orders/order_form.html", initial=initial, form_kwargs={"user": request.user}, products=Product.objects.active(),
        back=order.get_absolute_url() if order else reverse("orders"),
        success=lambda o: f"{o} confirmed." if confirm else f"{o} saved as a draft. No stock is reserved yet.")


def order_line_row(request):
    """HTMX: one more product row."""
    demand(request.user, "orders.edit")
    return render(request, "orders/_line.html", {"products": Product.objects.active(), "product_id": None, "quantity": ""})


def availability(request):
    """HTMX: how much of a product could be reserved at the chosen warehouse."""
    demand(request.user, "orders.view")
    product, location = request.GET.get("product", ""), request.GET.get("location", "")
    if not (product.isdigit() and location.isdigit()):
        return HttpResponse("")
    product, location = Product.objects.filter(pk=product).first(), Location.objects.filter(pk=location).first()
    if not product or not location:
        return HttpResponse("")
    total = sum((b.free for b in eligible_balances(product, location=location)), Decimal(0))
    return render(request, "orders/_available.html", {"total": total, "product": product, "location": location})


def order_trace(request, pk):
    """Backward trace: from an order to the batches, deliveries and suppliers behind it (NFR-P2)."""
    demand(request.user, "trace.view")
    order = get_object_or_404(CustomerOrder.objects.select_related("customer", "location"), pk=pk)
    sent = list(DispatchAllocation.objects.filter(dispatch__order=order)
                .select_related("dispatch", "location", "batch__supplier", "batch__product")
                .prefetch_related("batch__receipts__location").order_by("dispatch__dispatched_at", "id"))
    missing = [f"{a.dispatch}: {a.batch} has no delivery on record." for a in sent if not a.batch.receipts.all()]
    return render(request, "orders/trace.html", {
        "title": f"Where {order} came from", "order": order, "sent": sent, "missing": list(dict.fromkeys(missing))})


def order_detail(request, pk):
    demand(request.user, "orders.view")
    order = get_object_or_404(CustomerOrder.objects.select_related("customer", "location", "created_by"), pk=pk)
    lines = list(order.lines.select_related("product").prefetch_related("reservations__batch", "reservations__location"))
    flagged = []
    for line in lines:
        line.order = order
        line.held = [r for r in line.reservations.all() if r.quantity]
        if order.is_open:
            flagged += [r.batch.block_text() for r in line.held if not r.batch.sendable]
            flagged += [f"{r.batch}: {r.taken_reason}." for r in line.reservations.all() if r.taken_reason]
    dispatches = order.dispatches.select_related("dispatched_by").prefetch_related(
        "allocations__batch", "allocations__location", "allocations__line__product", "allocations__returns__restriction")
    return render(request, "orders/order.html", {
        "title": order.code, "order": order, "lines": lines, "flagged": list(dict.fromkeys(flagged)), "dispatches": dispatches,
        "short": any(line.unallocated > 0 for line in lines)})


@require_POST
def order_confirm(request, pk):
    order = get_object_or_404(CustomerOrder, pk=pk)
    demand(request.user, "orders.edit", order.location)
    return button_action(request, lambda: services.confirm_order(request.user, order), action="order_confirm",
                         success=f"{order} confirmed.", back=order)


@require_POST
def order_reallocate(request, pk):
    order = get_object_or_404(CustomerOrder, pk=pk)
    demand(request.user, "orders.edit", order.location)
    return button_action(request, lambda: services.reallocate(request.user, order), action="order_reallocate",
                         success=f"{order} now uses the stock that is available.", back=order)


def order_cancel(request, pk):
    order = get_object_or_404(CustomerOrder, pk=pk)
    demand(request.user, "orders.edit", order.location)
    return action_page(
        request, forms.CancelForm, lambda d: services.cancel_order(request.user, order, d["reason"]), action="order_cancel",
        title=f"Cancel {order}", submit="Cancel this order", danger=True, back=order.get_absolute_url(),
        intro="Its reserved stock becomes available to other orders. The order stays in the records as Cancelled.",
        success=f"{order} cancelled. Its reserved stock has been released.")


class _OrderList:
    def get_absolute_url(self):
        return reverse("orders")


@require_POST
def order_delete(request, pk):
    order = get_object_or_404(CustomerOrder, pk=pk)
    demand(request.user, "orders.edit", order.location)

    def perform():
        services.delete_draft(request.user, order)
        return _OrderList()

    return button_action(request, perform, action="order_delete", success=f"{order.code} deleted.", back=order)


def line_quantity(request, pk):
    line = get_object_or_404(OrderLine.objects.select_related("order__location", "product"), pk=pk)
    demand(request.user, "orders.edit", line.order.location)
    return action_page(
        request, forms.QuantityForm, lambda d: services.change_quantity(request.user, line, d["quantity"]), action="order_quantity",
        title=f"Change {line.product}", submit="Save quantity", back=line.order.get_absolute_url(),
        intro=f"Ordered {show(line.quantity)}, dispatched {show(line.dispatched)}, reserved {show(line.reserved)}.",
        initial={"quantity": show(line.quantity).replace(",", "")}, success="Quantity changed.")


def _dispatch_rows(user, order, posted):
    """Every batch that could be sent for each line, with this order's reservations filled in first."""
    allowed = {x.pk: x for x in user_locations(user)}
    lines = [x for x in order.lines.select_related("product") if x.outstanding > 0]
    for line in lines:
        own = {(r.batch_id, r.location_id): r for r in line.reservations.filter(quantity__gt=0).select_related("batch", "location")}
        line.options, seen = [], set()
        for balance in eligible_balances(line.product):
            key = (balance.batch_id, balance.location_id)
            held = own[key].quantity if key in own else Decimal(0)
            usable = balance.free + held
            if usable <= 0 or balance.location_id not in allowed:
                continue
            seen.add(key)
            name = f"q-{line.pk}-{balance.batch_id}-{balance.location_id}"
            line.options.append({
                "name": name, "batch": balance.batch, "location": balance.location, "usable": usable, "reserved": held,
                "value": posted.get(name, "") if posted else (show(held).replace(",", "") if held else "")})
        line.options.sort(key=lambda o: (o["location"].pk != order.location_id))
        line.blocked = [r for key, r in own.items() if key not in seen]
    return lines


def dispatch_new(request, pk):
    order = get_object_or_404(CustomerOrder.objects.select_related("customer", "location"), pk=pk)
    demand(request.user, "orders.dispatch")
    error, shortage = "", False
    if request.method == "POST":
        picks = []
        try:
            for name, value in request.POST.items():
                if name.startswith("q-") and value.strip():
                    line_id, batch_id, location_id = (int(x) for x in name.split("-")[1:])
                    quantity = Decimal(value)
                    if not quantity.is_finite() or quantity < 0 or quantity.as_tuple().exponent < -3:
                        raise InvalidOperation
                    picks.append((line_id, batch_id, get_object_or_404(Location, pk=location_id), quantity))
        except (ValueError, InvalidOperation):
            error = "Enter quantities as positive numbers."
        else:
            try:
                result = once(request, "dispatch", lambda: services.dispatch_order(
                    request.user, order, picks, note=request.POST.get("note", ""),
                    send_available=request.POST.get("mode") == "available"))
            except AlreadyRecorded as exc:
                return already_recorded(request, exc)
            except RuleError as exc:
                error, shortage = exc.message, exc.data.get("shortage", False)
                if exc.data.get("blocked"):
                    record(request.user, "dispatch_refused", order, location=order.location, detail=exc.message)
            else:
                messages.success(request, f"{result} recorded.")
                return redirect(result)
    order.refresh_from_db()
    if not order.is_open and not error:
        error = f"{order} is {order.get_status_display()}, so nothing can be dispatched against it."
    return render(request, "orders/dispatch_form.html", {
        "title": f"Dispatch {order}", "order": order, "error": error, "shortage": shortage,
        "lines": _dispatch_rows(request.user, order, request.POST) if order.is_open else []},
        status=422 if request.method == "POST" else 200)


def dispatches(request):
    demand(request.user, "orders.view")
    rows = Dispatch.objects.select_related("order__customer", "dispatched_by").annotate(total=Sum("allocations__quantity")).order_by("-id")
    if q := request.GET.get("q", "").strip():
        rows = rows.filter(Q(code__icontains=q) | Q(order__code__icontains=q) | Q(order__customer__name__icontains=q))
    return render(request, "orders/dispatches.html", {"title": "Dispatches", "page": paged(request, rows), "q": q})


def dispatch_detail(request, pk):
    demand(request.user, "orders.view")
    row = get_object_or_404(Dispatch.objects.select_related("order__customer", "dispatched_by"), pk=pk)
    return render(request, "orders/dispatch.html", {
        "title": row.code, "dispatch": row,
        "allocations": row.allocations.select_related("batch", "location", "line__product").prefetch_related("returns__restriction")})


def return_new(request, pk):
    allocation = get_object_or_404(
        DispatchAllocation.objects.select_related("batch__product", "dispatch__order__customer", "location"), pk=pk)
    demand(request.user, "orders.return")
    return action_page(
        request, forms.ReturnForm, lambda d: services.record_return(request.user, allocation, **d), action="return",
        title="Record a customer return", submit="Record return", back=allocation.dispatch.get_absolute_url(), batch=allocation.batch,
        intro=f"{allocation.dispatch.order} to {allocation.dispatch.order.customer.name}. Up to {show(allocation.returnable)} "
              f"{allocation.batch.product.unit} can come back. Returned stock is kept apart until a manager decides.",
        form_kwargs={"user": request.user}, initial={"location": allocation.location_id},
        success="Return recorded. The stock is quarantined until a manager decides.")
