import logging

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.permissions import demand
from core.audit import record
from core.web import action_page, button_action, paged
from stock.models import SupplierBatch

from . import forms, services
from .models import InvestigationNote, RecallCase, RecallReport
from .pdf import render_pdf
from .trace import build

log = logging.getLogger(__name__)


def _not_finished(request, batch, what, exc):
    """A trace or report that breaks off must say so, never look finished (UC-07, UC-08)."""
    log.exception("%s of %s failed", what, batch)
    record(request.user, f"{what}_failed", batch, detail=type(exc).__name__)
    why = "The records couldn't be read from the database." if isinstance(exc, DatabaseError) else "Some of its records couldn't be read."
    return render(request, "message.html", {
        "title": f"The {what} of {batch.code} couldn't be completed",
        "message": f"{why} Nothing was generated or saved, and no conclusion can be drawn about affected customers. Try again."}, status=500)


def _batch(pk):
    return get_object_or_404(SupplierBatch.objects.select_related("supplier", "product"), pk=pk)


def recalls(request):
    demand(request.user, "recalls.view")
    rows = RecallCase.objects.select_related("batch__product", "batch__supplier", "location", "raised_by")
    q, status = request.GET.get("q", "").strip(), request.GET.get("status", "")
    if q:
        rows = rows.filter(Q(code__icontains=q) | Q(batch__code__icontains=q) | Q(batch__supplier_code__icontains=q)
                           | Q(batch__product__name__icontains=q) | Q(batch__supplier__name__icontains=q))
    if status == "open":
        rows = rows.filter(status__in=RecallCase.UNDECIDED)
    elif status in RecallCase.Status.values:
        rows = rows.filter(status=status)
    return render(request, "recalls/recalls.html", {
        "title": "Recalls", "page": paged(request, rows), "q": q, "status": status, "statuses": RecallCase.Status.choices})


def flag(request, pk=None):
    demand(request.user, "recalls.flag")
    if pk is None:
        return redirect(reverse("batches") + "?next=flag")
    batch = _batch(pk)
    return action_page(
        request, forms.FlagForm, lambda d: services.flag_batch(request.user, batch, **d), action="flag",
        title="Flag a suspected issue", submit="Flag and hold this batch", danger=True, back=batch.get_absolute_url(), batch=batch,
        intro="The batch goes on hold at every location straight away, until a manager decides.",
        form_kwargs={"batch": batch},
        success=lambda c: f"{c} raised. {c.batch} is on hold at every location." if not c.failed_holds
        else f"{c} raised, but it needs attention: the hold failed at some locations.")


def recall_detail(request, pk):
    demand(request.user, "recalls.view")
    case = get_object_or_404(RecallCase.objects.select_related("batch__product", "batch__supplier", "location", "raised_by"), pk=pk)
    return render(request, "recalls/recall.html", {
        "title": case.code, "case": case, "holds": case.holds.select_related("location"),
        "decisions": case.decisions.select_related("decided_by"),
        "undecided": case.status in RecallCase.UNDECIDED and not case.decisions.exists(),
        "balances": case.batch.balances.select_related("location").prefetch_related("batch__restrictions"),
        "movements": case.batch.movements.select_related("origin", "destination", "user")})


def recall_decide(request, pk):
    demand(request.user, "recalls.decide")
    case = get_object_or_404(RecallCase.objects.select_related("batch__product"), pk=pk)
    return action_page(
        request, forms.DecideForm, lambda d: services.decide(request.user, case, **d), action="recall_decide",
        title=f"Decide {case}", submit="Record decision", back=case.get_absolute_url(), batch=case.batch,
        intro=f"Reported at {case.location}: {case.reason}",
        success=lambda c: f"{c}: {c.get_status_display()}.")


def recall_reverse(request, pk):
    demand(request.user, "recalls.reverse")
    case = get_object_or_404(RecallCase.objects.select_related("batch__product"), pk=pk)
    return action_page(
        request, forms.ReverseForm, lambda d: services.decide(request.user, case, action="reverse", **d), action="recall_reverse",
        title=f"Reverse {case}", submit="Reverse this recall", danger=True, back=case.get_absolute_url(), batch=case.batch,
        intro="The original recall stays in the history. Eligible stock can be sent to customers again.",
        success=lambda c: f"{c} reversed.")


@require_POST
def recall_retry(request, pk):
    case = get_object_or_404(RecallCase, pk=pk)
    return button_action(
        request, lambda: services.retry_holds(request.user, case), action="recall_retry", back=case,
        success=lambda c: "The hold still fails at some locations." if c.failed_holds else "The batch is now held at every location.")


def trace(request, pk):
    demand(request.user, "trace.view")
    batch = _batch(pk)
    try:
        content, missing = build(batch)
    except Exception as exc:
        return _not_finished(request, batch, "trace", exc)
    return render(request, "recalls/trace.html", {
        "title": f"Trace {batch.code}", "batch": batch, "content": content, "missing": missing,
        "notes": batch.notes.filter(archived_at=None).select_related("written_by"), "note_form": forms.NoteForm()})


@require_POST
def note_add(request, pk):
    demand(request.user, "trace.view")
    batch = _batch(pk)
    return button_action(request, lambda: services.add_note(request.user, batch, request.POST.get("text", "")), action="note",
                         success="Note saved.", back=reverse("batch_trace", args=[pk]))


def note_archive(request, pk):
    demand(request.user, "archive.delete")
    note = get_object_or_404(InvestigationNote, pk=pk)
    return action_page(
        request, forms.ArchiveForm, lambda d: services.archive(request.user, note, d["reason"]), action="note_archive",
        title="Delete this note", submit="Delete note", danger=True, back=note.get_absolute_url(), intro=note.text,
        success="Note deleted. Administrators and auditors can still see it in the archive.")


# ---------------------------------------------------------------- recall reports

def recall_reports(request):
    demand(request.user, "reports.view")
    rows = RecallReport.objects.filter(archived_at=None).select_related("batch__product", "generated_by")
    if q := request.GET.get("q", "").strip():
        rows = rows.filter(Q(code__icontains=q) | Q(batch__code__icontains=q) | Q(batch__supplier_code__icontains=q)
                           | Q(batch__product__name__icontains=q))
    return render(request, "recalls/reports.html", {"title": "Recall reports", "page": paged(request, rows.defer("content")), "q": q})


@require_POST
def report_generate(request, pk):
    demand(request.user, "reports.recall")
    batch = _batch(pk)
    try:
        return button_action(request, lambda: services.generate_report(request.user, batch), action="report_generate",
                             success="Report generated. Review it, then confirm it.", back=reverse("batch_trace", args=[pk]))
    except PermissionDenied:
        raise
    except Exception as exc:
        return _not_finished(request, batch, "report", exc)


def _report(request, pk):
    demand(request.user, "reports.view")
    report = get_object_or_404(RecallReport.objects.select_related("batch__product", "generated_by", "confirmed_by"), pk=pk)
    if report.archived_at:
        demand(request.user, "archive.view")
    return report


def report_detail(request, pk):
    report = _report(request, pk)
    changed = []
    if not report.confirmed_at and not report.archived_at:
        changed = services.differences(report, build(report.batch)[0])
    return render(request, "recalls/report.html", {
        "title": report.code, "report": report, "content": report.content, "changed": changed, "note_form": forms.NoteForm()})


@require_POST
def report_confirm(request, pk):
    report = _report(request, pk)
    return button_action(request, lambda: services.confirm_report(request.user, report), action="report_confirm",
                         success="Report confirmed. It matches the records.", back=report)


def report_pdf(request, pk):
    """A failed export says so and never claims success (FR-087)."""
    report = _report(request, pk)
    quiet = request.headers.get("X-Requested-With") == "fetch"
    try:
        pdf = render_pdf(report, request.user)
    except Exception:
        log.exception("PDF export of %s failed", report)
        record(request.user, "export_failed", report, detail="PDF")
        text = f"The PDF for {report} couldn't be created. Nothing was saved. Try again."
        if quiet:
            return JsonResponse({"error": text}, status=500)
        messages.error(request, text)
        return redirect(report)
    record(request.user, "report_exported", report, detail="PDF")
    return HttpResponse(pdf, content_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{report.code}-{report.content["batch"]["code"]}.pdf"'})


def report_archive(request, pk):
    demand(request.user, "archive.delete")
    report = _report(request, pk)
    return action_page(
        request, forms.ArchiveForm, lambda d: _archive_report(request.user, report, d["reason"]), action="report_archive",
        title=f"Delete {report}", submit="Delete report", danger=True, back=report.get_absolute_url(),
        intro="The report disappears from the lists. Administrators and auditors can still open it in the archive.",
        success=f"{report} deleted.")


class _Back:
    def __init__(self, url):
        self.url = url

    def get_absolute_url(self):
        return self.url


def _archive_report(user, report, reason):
    services.archive(user, report, reason)
    return _Back(reverse("recall_reports"))


def archive(request):
    demand(request.user, "archive.view")
    return render(request, "recalls/archive.html", {
        "title": "Archive",
        "reports": RecallReport.objects.exclude(archived_at=None).select_related("batch", "archived_by").defer("content"),
        "notes": InvestigationNote.objects.exclude(archived_at=None).select_related("batch", "archived_by", "written_by")})
