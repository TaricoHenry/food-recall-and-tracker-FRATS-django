from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.db import transaction
from django.utils import timezone

from core.audit import record

from .models import User


class LockoutBackend(ModelBackend):
    """Locks an account for 15 minutes after 5 failed logins in a row (NFR-SEC1)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or password is None:
            return None
        with transaction.atomic():
            user = User.objects.select_for_update().filter(username=username).first()
            if user is None:
                User().set_password(password)  # same work as a real check, so timing gives nothing away
                record(None, "login_failed", detail=f"Unknown user name: {username[:100]}")
                return None
            if user.is_locked:
                record(user, "login_blocked", user, detail="Account is locked")
                return None
            if user.check_password(password) and self.user_can_authenticate(user):
                if user.failed_logins or user.locked_until:
                    user.failed_logins, user.locked_until = 0, None
                    user.save(update_fields=["failed_logins", "locked_until"])
                return user
            user.failed_logins += 1
            record(user, "login_failed", user, detail=f"Failed login {user.failed_logins}")
            if user.failed_logins >= settings.LOCKOUT_FAILURES:
                user.failed_logins = 0
                user.locked_until = timezone.now() + timedelta(minutes=settings.LOCKOUT_MINUTES)
                record(user, "account_locked", user, detail=f"Locked for {settings.LOCKOUT_MINUTES} minutes")
            user.save(update_fields=["failed_logins", "locked_until"])
        return None
