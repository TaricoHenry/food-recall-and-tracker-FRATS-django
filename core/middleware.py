from django.shortcuts import redirect
from django.urls import reverse

from .audit import current_ip


class RequestContextMiddleware:
    """Remembers the caller's address for the history, and enforces a first-login password change."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_ip.set(request.META.get("REMOTE_ADDR") or None)
        try:
            user = request.user
            if user.is_authenticated and user.must_change_password:
                allowed = {reverse("password_change"), reverse("logout")}
                if request.path not in allowed and not request.path.startswith("/static/"):
                    return redirect("password_change")
            response = self.get_response(request)
            if user.is_authenticated:
                response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
            return response
        finally:
            current_ip.reset(token)
