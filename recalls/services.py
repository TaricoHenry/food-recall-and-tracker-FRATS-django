from django.db import DatabaseError, transaction
from django.utils import timezone

from accounts.permissions import demand
from core.audit import record
from core.errors import RuleError
from stock.models import StockBalance
from stock.services import lock_batch, refresh_status

from .models import InvestigationNote, RecallCase, RecallDecision, RecallHold, RecallReport
from .trace import build

Status = RecallCase.Status
Action = RecallDecision.Action


def _hold_location(balance):
    balance.on_hold = True
    balance.save(update_fields=["on_hold"])


def _apply_holds(case):
    """Hold the batch at every location, recording any that fail. The batch-wide status blocks dispatch either way."""
    problems = False
    for balance in StockBalance.objects.select_for_update().filter(batch=case.batch).select_related("location"):
        applied, problem = True, ""
        try:
            with transaction.atomic():
                _hold_location(balance)
        except DatabaseError as exc:
            applied, problem, problems = False, str(exc)[:300], True
        RecallHold.objects.update_or_create(
            case=case, location=balance.location, defaults={"quantity": balance.on_hand, "applied": applied, "problem": problem})
    return not problems


def _lock_case(case):
    batch = lock_batch(case.batch)
    case = RecallCase.objects.select_for_update().get(pk=case.pk)
    case.batch = batch
    return case


def _save(case, status):
    case.status = status
    case.save(update_fields=["status"])


@transaction.atomic
def flag_batch(user, batch, *, location, reason):
    """Any staff member can raise this. The hold is immediate and covers every location (FR-065, FR-066)."""
    demand(user, "recalls.flag")
    if location is None:
        raise RuleError("Choose the location where the issue was found.", field="location")
    if not reason.strip():
        raise RuleError("Describe the suspected issue.", field="reason")
    batch = lock_batch(batch)
    if not batch.balances.filter(location=location).exists():
        raise RuleError(f"{batch} has never been held at {location}.", field="location")
    case = RecallCase.objects.create(batch=batch, location=location, reason=reason, raised_by=user)
    refresh_status(batch, user, f"Flagged: {reason}")
    if not _apply_holds(case):
        _save(case, Status.ATTENTION)
    record(user, "batch_flagged", case, location=location, detail=reason, changes={
        "batch": batch, "held at": [h.location for h in case.holds.all() if h.applied],
        "hold failed at": [h.location for h in case.holds.all() if not h.applied]})
    return case


@transaction.atomic
def retry_holds(user, case):
    demand(user, "recalls.flag")
    case = _lock_case(case)
    if case.status not in RecallCase.ACTIVE:
        raise RuleError(f"{case} is closed.")
    ok = _apply_holds(case)
    confirmed = case.decisions.filter(action=Action.CONFIRM).exists()
    _save(case, (Status.CONFIRMED if confirmed else Status.SUSPECTED) if ok else Status.ATTENTION)
    refresh_status(case.batch, user)
    record(user, "holds_retried", case, location=case.location, changes={"every location held": ok})
    return case


@transaction.atomic
def decide(user, case, *, action, reason, evidence="", reviewed=False):
    demand(user, "recalls.reverse" if action == Action.REVERSE else "recalls.decide")
    if not reason.strip():
        raise RuleError("Give a reason for the decision.", field="reason")
    if action != Action.CONFIRM and not evidence.strip():
        raise RuleError("Record the evidence for making this batch available again.", field="evidence")
    case = _lock_case(case)
    if action == Action.REVERSE:
        if case.status != Status.CONFIRMED:
            raise RuleError("Only a confirmed recall can be reversed.")
        if not reviewed:
            raise RuleError("Confirm that you have reviewed the affected stock.", field="reviewed")
    elif case.status not in RecallCase.UNDECIDED or case.decisions.exists():
        raise RuleError(f"{case} has already been decided.")
    RecallDecision.objects.create(case=case, action=action, reason=reason, evidence=evidence, decided_by=user)
    if action == Action.CONFIRM:
        _save(case, Status.CONFIRMED)
        refresh_status(case.batch, user, reason)
        if not _apply_holds(case):
            _save(case, Status.ATTENTION)
    else:
        _save(case, Status.RELEASED if action == Action.RELEASE else Status.REVERSED)
        refresh_status(case.batch, user, reason)
    record(user, {"confirm": "recall_confirmed", "release": "batch_released", "reverse": "recall_reversed"}[action], case,
           location=case.location, detail=reason,
           changes={"batch": case.batch, "evidence": evidence, "batch status": case.batch.get_status_display()})
    return case


@transaction.atomic
def add_note(user, batch, text):
    demand(user, "trace.view")
    if not text.strip():
        raise RuleError("Write a note first.", field="text")
    note = InvestigationNote.objects.create(batch=batch, text=text, written_by=user)
    record(user, "note_added", note, detail=text)
    return note


@transaction.atomic
def archive(user, obj, reason):
    """'Deleting' a report or note hides it and keeps the evidence (NFR-S5)."""
    demand(user, "archive.delete")
    if not reason.strip():
        raise RuleError("Give a reason for deleting this.", field="reason")
    obj = type(obj).objects.select_for_update().get(pk=obj.pk)
    if obj.archived_at:
        raise RuleError("This has already been deleted.")
    obj.archived_at, obj.archived_by, obj.archive_reason = timezone.now(), user, reason[:300]
    obj.save(update_fields=["archived_at", "archived_by", "archive_reason"])
    record(user, "archived", obj, detail=reason)
    return obj


# ---------------------------------------------------------------- recall reports

@transaction.atomic
def generate_report(user, batch):
    demand(user, "reports.recall")
    batch = lock_batch(batch)  # nothing about the batch can move while the report is put together
    content, missing = build(batch)
    report = RecallReport.objects.create(
        batch=batch, content=content, missing=missing, generated_by=user, generated_at=timezone.now(),
        criteria={"Supplier": str(batch.supplier), "Product": str(batch.product), "Supplier batch code": batch.supplier_code,
                  "Batch": batch.code, "Scope": "All locations, all dates"})
    record(user, "report_generated", report, changes={"batch": batch, "missing": missing})
    return report


def differences(report, content):
    """Report sections that no longer match the records. Notes may be added while reviewing."""
    names = {"batch": "Batch details", "receipts": "Receipts", "stock": "Remaining stock", "in_transit": "Stock in transit",
             "movements": "Movement history", "supplied": "Orders supplied", "outstanding": "Outstanding orders", "cases": "Recall cases"}
    return [label for key, label in names.items() if report.content.get(key) != content.get(key)]


@transaction.atomic
def confirm_report(user, report):
    demand(user, "reports.recall")
    batch = lock_batch(report.batch)
    report = RecallReport.objects.select_for_update().get(pk=report.pk)
    if report.archived_at or report.confirmed_at:
        raise RuleError(f"{report} can't be confirmed again.")
    content, missing = build(batch)
    changed = differences(report, content)
    if changed:
        raise RuleError(f"The records have changed since this report was generated ({', '.join(changed)}). Generate it again.")
    report.content["notes"] = content["notes"]
    report.missing = missing
    report.confirmed_by, report.confirmed_at = user, timezone.now()
    report.save()
    record(user, "report_confirmed", report, changes={"missing": missing})
    return report
