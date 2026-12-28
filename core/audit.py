from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal

from django.db import models

from .models import AuditEntry

current_ip = ContextVar("current_ip", default=None)
SECRET_FIELDS = {"password", "last_login", "failed_logins", "locked_until"}


def plain(value):
    if isinstance(value, models.Model):
        return str(value)
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return [plain(v) for v in value]
    return value


def snapshot(obj):
    """Field values as they are in memory, for a before/after comparison."""
    out = {}
    for f in obj._meta.concrete_fields:
        if f.primary_key or f.name in SECRET_FIELDS or f.name == "code":
            continue
        value = getattr(obj, f.name) if f.is_relation else f.value_from_object(obj)
        out[str(f.verbose_name)] = plain(value)
    return out


def record(user, action, obj=None, *, changes=None, location=None, detail=""):
    """Write one history line. Call it inside the same transaction as the change itself."""
    if user is not None and not user.is_authenticated:
        user = None
    return AuditEntry.objects.create(
        user=user,
        username=user.username if user else "",
        action=action,
        object_type=obj._meta.verbose_name if obj is not None else "",
        object_id=obj.pk if obj is not None else None,
        object_label=str(obj)[:200] if obj is not None else "",
        location=location,
        changes={k: plain(v) for k, v in (changes or {}).items()},
        detail=detail,
        ip=current_ip.get(),
    )


def record_change(user, action, obj, before, **kwargs):
    after = snapshot(obj)
    changed = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
    return record(user, action, obj, changes=changed, **kwargs) if changed else None
