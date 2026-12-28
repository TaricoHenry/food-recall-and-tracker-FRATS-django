from recalls.models import RecallCase
from stock.models import StockAdjustment, StockRestriction, StockTransfer


def shell(request):
    match = getattr(request, "resolver_match", None)
    return {"section": (match.url_name or "").split("_")[0] if match else "", "url_name": match.url_name if match else "",
            "alerts": alerts(request)}


def alerts(request):
    """What this person has to decide, shown on every page so a new issue is noticed straight away (UC-06 step 6)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    counts = {}
    if user.can("recalls.decide"):
        counts["recalls"] = RecallCase.objects.filter(status__in=RecallCase.UNDECIDED).count()
    here = user.location_ids
    for permission, name, rows, field in (
        ("stock.resolve", "transfers", StockTransfer.objects.filter(status="discrepancy"), "destination"),
        ("stock.approve", "adjustments", StockAdjustment.objects.filter(status="pending"), "location"),
        ("stock.release", "restrictions", StockRestriction.objects.filter(remaining__gt=0), "location"),
    ):
        if user.can(permission):
            counts[name] = (rows.filter(**{f"{field}__in": here}) if here else rows).count()
    return counts
