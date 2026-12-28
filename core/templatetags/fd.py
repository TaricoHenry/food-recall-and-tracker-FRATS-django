import uuid
from decimal import Decimal

from django import template
from django.utils.html import format_html

register = template.Library()

TONES = {
    "Available": "ok", "Fully dispatched": "ok", "Completed": "ok", "Applied": "ok", "Confirmed report": "ok", "Active": "ok",
    "Pending": "info", "In transit": "info", "Partially dispatched": "info", "Draft": "muted", "Cancelled": "muted",
    "Inactive": "muted", "Released": "muted", "Reversed": "muted", "Closed": "muted", "Rejected": "muted", "No stock": "muted",
    "On hold": "warn", "Quarantined": "warn", "Damaged": "warn", "Returned": "warn", "Partly withheld": "warn",
    "Awaiting approval": "warn", "Discrepancy": "warn", "Suspected": "warn", "Open": "warn", "Incomplete": "warn",
    "Needs reallocation": "warn", "Locked": "warn", "Complete": "ok",
    "Recalled": "bad", "Recall confirmed": "bad", "Pending attention": "bad", "Expired": "bad", "Past best before": "bad",
}


@register.filter
def qty(value):
    if value in (None, ""):
        return "0"
    text = format(Decimal(str(value)).normalize(), ",f")
    return text


@register.simple_tag
def badge(text):
    text = str(text)
    return format_html('<span class="badge {}">{}</span>', TONES.get(text, "muted"), text)


@register.simple_tag
def token():
    return format_html('<input type="hidden" name="token" value="{}">', uuid.uuid4())


@register.simple_tag(takes_context=True)
def can(context, permission):
    user = context["request"].user
    return user.is_authenticated and user.can(permission)


@register.simple_tag(takes_context=True)
def page_url(context, number):
    params = context["request"].GET.copy()
    params["page"] = number
    return "?" + params.urlencode()


@register.filter
def get(mapping, key):
    return mapping.get(key) if mapping else None
