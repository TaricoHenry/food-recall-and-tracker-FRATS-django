from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.html import escape

from accounts.permissions import demand
from catalog.models import Location, Product
from core.web import action_page, button_action, paged

from . import forms, services
from .models import (
    BatchReceipt, StockAdjustment, StockBalance, StockMovement, StockRestriction, StockTransfer, SupplierBatch,
)


def search_batches(q):
    """Every word must match the supplier, product, supplier batch code or our batch number (FR-072)."""
    rows = SupplierBatch.objects.select_related("supplier", "product")
    for word in q.split():
        rows = rows.filter(
            Q(supplier_code__icontains=word) | Q(code__icontains=word) | Q(supplier__name__icontains=word)
            | Q(supplier__code=word) | Q(product__name__icontains=word) | Q(product__sku__icontains=word))
    return rows


def stock(request):
    demand(request.user, "stock.view")
    rows = StockBalance.objects.filter(on_hand__gt=0).select_related("batch__product", "batch__supplier", "location")
    q, location = request.GET.get("q", "").strip(), None
    if q:
        rows = rows.filter(batch__in=search_batches(q).values("pk"))
    if request.GET.get("location", "").isdigit():
        location = get_object_or_404(Location, pk=request.GET["location"])
        rows = rows.filter(location=location)
    totals = (rows.order_by("batch__product__name").values("batch__product_id", "batch__product__name", "batch__product__unit")
              .annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved"), withheld=Sum("withheld")))
    page = paged(request, rows.order_by("location__name", "batch__product__name", "batch__expiry_date", "id")
                 .prefetch_related("batch__restrictions"), 50)
    transit = StockTransfer.objects.exclude(status="completed").select_related("batch__product", "source", "destination")
    if location:
        transit = transit.filter(Q(source=location) | Q(destination=location))
    return render(request, "stock/stock.html", {
        "title": f"Stock at {location}" if location else "Warehouse stock", "page": page, "q": q, "location": location,
        "locations": Location.objects.all(), "totals": totals if location or q else None, "transit": transit[:20]})


def batches(request):
    demand(request.user, "stock.view")
    q, status = request.GET.get("q", "").strip(), request.GET.get("status", "")
    rows = search_batches(q)
    if status in SupplierBatch.Status.values:
        rows = rows.filter(status=status)
    elif status == "inspection":
        rows = rows.filter(inspection_hold=True)
    return render(request, "stock/batches.html", {
        "title": "Batches", "page": paged(request, rows.annotate(total=Sum("balances__on_hand")).order_by("-id")), "q": q, "status": status,
        "next": request.GET.get("next") if request.GET.get("next") in ("flag", "trace", "report") else "",
        "statuses": SupplierBatch.Status.choices})


def batch_detail(request, pk):
    demand(request.user, "stock.view")
    batch = get_object_or_404(SupplierBatch.objects.select_related("supplier", "product"), pk=pk)
    balances = batch.balances.select_related("location").prefetch_related("batch__restrictions").order_by("location__name")
    rows = [b for b in balances if b.on_hand or b.reserved]
    transit = services.in_transit(batch)
    return render(request, "stock/batch.html", {
        "title": batch.code, "batch": batch, "balances": rows, "transit": transit,
        "total": sum((b.on_hand for b in rows), Decimal(0)) + transit,
        "receipts": batch.receipts.select_related("location", "recorded_by"),
        "movements": batch.movements.select_related("origin", "destination", "user"),
        "transfers": batch.transfers.exclude(status="completed").select_related("source", "destination"),
        "restrictions": batch.restrictions.filter(remaining__gt=0).select_related("location"),
        "cases": batch.cases.select_related("raised_by", "location"),
        "problems": services.reconcile(batch)})


def receipt_new(request):
    demand(request.user, "stock.receive")
    return action_page(
        request, forms.ReceiptForm, lambda d: services.receive(request.user, **d), action="receipt", title="New receipt",
        template="stock/receipt_form.html", form_kwargs={"user": request.user}, submit="Confirm receipt",
        back=reverse("batches"), initial={k: request.GET[k] for k in ("supplier", "product", "supplier_code", "unit") if k in request.GET},
        success=lambda r: f"{r} recorded. {services.show(r.quantity)} {r.unit} added to {r.batch} at {r.location}.")


def product_unit(request):
    """HTMX: fill in the unit when a product is chosen."""
    pk = request.GET.get("product", "")
    product = Product.objects.filter(pk=pk).first() if pk.isdigit() else None
    note = "" if product is None else (
        "This product needs an expiry date" if product.expiry_required else "This product doesn't need an expiry date")
    return HttpResponse(
        f'<input type="text" name="unit" id="id_unit" maxlength="30" required value="{escape(product.unit if product else "")}">'
        f'<small class="help">{escape(note)}</small>')


def receipt_detail(request, pk):
    demand(request.user, "stock.view")
    receipt = get_object_or_404(
        BatchReceipt.objects.select_related("batch__supplier", "batch__product", "location", "recorded_by"), pk=pk)
    return render(request, "stock/receipt.html", {"title": receipt.code, "receipt": receipt})


def _batch(pk):
    return get_object_or_404(SupplierBatch.objects.select_related("product", "supplier"), pk=pk)


def batch_dates(request, pk):
    demand(request.user, "stock.release")
    batch = _batch(pk)
    return action_page(
        request, forms.DatesForm, lambda d: services.correct_dates(request.user, batch, **d), action="dates",
        title=f"Correct the dates of {batch}", submit="Save dates", back=batch.get_absolute_url(), batch=batch,
        initial={"expiry_date": batch.expiry_date, "best_before_date": batch.best_before_date}, success="Dates corrected.")


def transfer_new(request, pk):
    demand(request.user, "stock.transfer")
    batch = _batch(pk)
    return action_page(
        request, forms.TransferForm, lambda d: services.send_transfer(request.user, batch, **d), action="transfer",
        title="Send a transfer", submit="Send transfer", back=batch.get_absolute_url(), batch=batch,
        form_kwargs={"user": request.user, "batch": batch}, initial=_only_location(batch, "source"),
        success=lambda t: f"{t} sent. It stays in transit until {t.destination} confirms it.")


def _only_location(batch, name):
    held = list(batch.balances.filter(on_hand__gt=0).values_list("location_id", flat=True)[:2])
    return {name: held[0]} if len(held) == 1 else {}


def transfers(request):
    demand(request.user, "stock.view")
    rows = StockTransfer.objects.select_related("batch__product", "source", "destination")
    status = request.GET.get("status", "open")
    if status == "open":
        rows = rows.exclude(status="completed")
    elif status in StockTransfer.Status.values:
        rows = rows.filter(status=status)
    return render(request, "stock/transfers.html", {
        "title": "Transfers", "page": paged(request, rows), "status": status, "statuses": StockTransfer.Status.choices})


def transfer_detail(request, pk):
    demand(request.user, "stock.view")
    transfer = get_object_or_404(StockTransfer.objects.select_related("batch__product", "source", "destination"), pk=pk)
    context = {"title": transfer.code, "transfer": transfer, "movements": transfer.movements.select_related("origin", "destination", "user")}
    user = request.user
    context["may_receive"] = transfer.status == "in_transit" and user.can("stock.transfer") and user.works_at(transfer.destination)
    context["may_resolve"] = transfer.status == "discrepancy" and user.can("stock.resolve") and user.works_at(transfer.destination)
    return render(request, "stock/transfer.html", context)


def transfer_receive(request, pk):
    transfer = get_object_or_404(StockTransfer.objects.select_related("batch__product", "source", "destination"), pk=pk)
    demand(request.user, "stock.transfer", transfer.destination)
    return action_page(
        request, forms.TransferReceiveForm, lambda d: services.receive_transfer(request.user, transfer, **d), action="transfer_receive",
        title=f"Receive {transfer}", submit="Confirm quantity received", back=transfer.get_absolute_url(), batch=transfer.batch,
        intro=f"{services.show(transfer.quantity)} {transfer.batch.product.unit} was sent from {transfer.source}.",
        initial={"quantity": services.show(transfer.quantity).replace(",", "")},
        success=lambda t: f"{t} completed." if t.status == "completed" else f"{t} received with a discrepancy. A manager needs to resolve it.")


def transfer_resolve(request, pk):
    transfer = get_object_or_404(StockTransfer.objects.select_related("batch__product", "source", "destination"), pk=pk)
    demand(request.user, "stock.resolve", transfer.destination)
    return action_page(
        request, forms.TransferResolveForm, lambda d: services.resolve_transfer(request.user, transfer, **d), action="transfer_resolve",
        title=f"Resolve {transfer}", submit="Resolve", back=transfer.get_absolute_url(), batch=transfer.batch,
        intro=f"Sent {services.show(transfer.quantity)}, received {services.show(transfer.received)} "
              f"({services.show(transfer.damaged)} damaged). {services.show(transfer.in_transit)} is unaccounted for.",
        initial={"resolution": "arrived" if transfer.in_transit else "accepted"}, success="Discrepancy resolved.")


def adjustment_new(request, pk):
    demand(request.user, "stock.adjust")
    batch = _batch(pk)
    corrects = StockMovement.objects.filter(batch=batch, pk=request.GET.get("corrects") or 0).first() \
        if request.GET.get("corrects", "").isdigit() else None
    return action_page(
        request, forms.AdjustmentForm, lambda d: services.request_adjustment(request.user, batch, corrects=corrects, **d),
        action="adjustment", title="Request a stock adjustment", submit="Request adjustment", back=batch.get_absolute_url(), batch=batch,
        intro=(f"Correcting: {corrects} on {corrects.at:%-d %b %Y}. The original entry stays in the history. " if corrects else "")
        + "Stock changes only after an operations manager approves.",
        form_kwargs={"user": request.user, "batch": batch}, initial=_only_location(batch, "location"),
        success=lambda a: f"{a} is waiting for a manager's approval. Stock hasn't changed yet.")


def adjustments(request):
    demand(request.user, "stock.view")
    rows = StockAdjustment.objects.select_related("batch__product", "location", "requested_by", "decided_by")
    status = request.GET.get("status", "")
    if status in StockAdjustment.Status.values:
        rows = rows.filter(status=status)
    return render(request, "stock/adjustments.html", {
        "title": "Adjustments", "page": paged(request, rows), "status": status, "statuses": StockAdjustment.Status.choices})


def adjustment_detail(request, pk):
    demand(request.user, "stock.view")
    adjustment = get_object_or_404(
        StockAdjustment.objects.select_related("batch__product", "location", "requested_by", "decided_by", "corrects"), pk=pk)
    may_decide = adjustment.status == "pending" and request.user.can("stock.approve") and request.user.works_at(adjustment.location)
    if request.method == "POST":
        demand(request.user, "stock.approve", adjustment.location)
        approve = request.POST.get("decision") == "approve"
        return button_action(
            request, lambda: services.decide_adjustment(request.user, adjustment, approve=approve, note=request.POST.get("note", "")),
            action="adjustment_decide", back=adjustment.get_absolute_url(),
            success="Adjustment applied." if approve else "Adjustment rejected. Stock hasn't changed.")
    return render(request, "stock/adjustment.html", {"title": adjustment.code, "adjustment": adjustment, "may_decide": may_decide})


def withhold(request, pk):
    demand(request.user, "stock.withhold")
    batch = _batch(pk)
    return action_page(
        request, forms.WithholdForm, lambda d: services.withhold(request.user, batch, **d), action="withhold",
        title="Withhold stock at one location", submit="Withhold stock", back=batch.get_absolute_url(), batch=batch,
        intro="The quantity stays in the records but can't be sent out. For a safety issue with the whole batch, flag the batch instead.",
        form_kwargs={"user": request.user, "batch": batch}, initial=_only_location(batch, "location"),
        success=lambda r: f"{services.show(r.quantity)} withheld at {r.location}.")


def restrictions(request):
    demand(request.user, "stock.view")
    rows = StockRestriction.objects.select_related("batch__product", "location")
    show = request.GET.get("show", "open")
    if show == "open":
        rows = rows.filter(remaining__gt=0)
    return render(request, "stock/restrictions.html", {"title": "Withheld stock", "page": paged(request, rows), "show": show})


def restriction_detail(request, pk):
    demand(request.user, "stock.view")
    row = get_object_or_404(StockRestriction.objects.select_related("batch__product", "location", "created_by"), pk=pk)
    return render(request, "stock/restriction.html", {
        "title": row.code, "row": row, "decisions": row.decisions.select_related("decided_by"),
        "may_decide": row.remaining and request.user.can("stock.release") and request.user.works_at(row.location)})


def restriction_decide(request, pk):
    row = get_object_or_404(StockRestriction.objects.select_related("batch__product", "location"), pk=pk)
    demand(request.user, "stock.release", row.location)
    return action_page(
        request, forms.RestrictionForm, lambda d: services.decide_restriction(request.user, row, **d), action="restriction_decide",
        title=f"Decide {row}", submit="Record decision", back=row.get_absolute_url(), batch=row.batch,
        intro=f"{services.show(row.remaining)} {row.batch.product.unit} is withheld at {row.location}.",
        initial={"quantity": services.show(row.remaining).replace(",", "")}, success="Decision recorded.")


def reconciliation(request):
    demand(request.user, "stock.view")
    return render(request, "stock/reconciliation.html", {
        "title": "Reconciliation", "problems": services.reconcile(), "checked": StockBalance.objects.count(),
        "movements": StockMovement.objects.count()})
