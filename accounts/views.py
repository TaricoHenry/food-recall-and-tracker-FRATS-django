from django.contrib import messages
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_POST

from core.audit import record, record_change, snapshot
from core.web import paged

from .forms import LoginForm, UserForm
from .models import User
from .permissions import PERMISSIONS, ROLE_PERMISSIONS, Role, demand


class Login(LoginView):
    template_name = "login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        record(self.request.user, "login")
        return response


class Logout(LogoutView):
    def post(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            record(request.user, "logout")
        return super().post(request, *args, **kwargs)


class PasswordChange(PasswordChangeView):
    template_name = "form.html"
    success_url = reverse_lazy("dashboard")
    extra_context = {"title": "Change your password", "submit": "Change password"}

    def form_valid(self, form):
        with transaction.atomic():
            form.user.must_change_password = False
            response = super().form_valid(form)
            record(self.request.user, "password_changed", self.request.user)
        messages.success(self.request, "Your password has been changed.")
        return response


def users(request):
    demand(request.user, "users.grant")
    rows = User.objects.prefetch_related("locations")
    q = request.GET.get("q", "").strip()
    if q:
        rows = rows.filter(Q(username__icontains=q) | Q(full_name__icontains=q))
    return render(request, "accounts/users.html", {"title": "Users", "page": paged(request, rows), "q": q})


def user_detail(request, pk):
    demand(request.user, "users.grant")
    person = get_object_or_404(User, pk=pk)
    allowed = sorted(PERMISSIONS[p] for p in ROLE_PERMISSIONS[Role(person.role)])
    return render(request, "accounts/user.html", {
        "title": person.full_name or person.username, "person": person, "allowed": allowed,
        "extra": [PERMISSIONS[p] for p in person.extra_permissions if p in PERMISSIONS],
        "can_edit_records": person.can("records.edit"), "granted_records": "records.edit" in person.extra_permissions})


def user_form(request, pk=None):
    demand(request.user, "users.manage")
    person = get_object_or_404(User, pk=pk) if pk else None
    before = {**snapshot(person), "locations": [str(x) for x in person.locations.all()]} if person else {}
    form = UserForm(request.POST or None, instance=person)
    if request.method == "POST" and form.is_valid():
        if person and person.pk == request.user.pk and (not form.cleaned_data["is_active"] or form.cleaned_data["role"] != Role.ADMIN):
            form.add_error(None, "You can't deactivate your own account or remove your own administrator role.")
        else:
            with transaction.atomic():
                user = form.save(commit=False)
                password = form.cleaned_data["password"]
                if password:
                    user.set_password(password)
                    user.must_change_password = True
                    user.failed_logins, user.locked_until = 0, None
                elif pk:
                    user.password = User.objects.values_list("password", flat=True).get(pk=pk)
                user.save()
                form.save_m2m()
                after = {**snapshot(user), "locations": [str(x) for x in user.locations.all()]}
                record(request.user, "user_updated" if pk else "user_created", user,
                       detail="Temporary password set" if password else "",
                       changes={k: [before.get(k), v] for k, v in after.items() if before.get(k) != v})
            messages.success(request, f"{user} saved.")
            return redirect(user)
    return render(request, "form.html", {
        "form": form, "title": f"Edit {person}" if person else "New user", "submit": "Save user",
        "back": person.get_absolute_url() if person else reverse("users")}, status=422 if request.method == "POST" else 200)


@require_POST
def user_grant(request, pk):
    """Managers and administrators can let someone else edit records (FR-009)."""
    demand(request.user, "users.grant")
    with transaction.atomic():
        person = get_object_or_404(User.objects.select_for_update(), pk=pk)
        before = snapshot(person)
        granted = set(person.extra_permissions)
        granted ^= {"records.edit"}
        person.extra_permissions = sorted(granted)
        person.save(update_fields=["extra_permissions"])
        record_change(request.user, "permission_changed", person, before)
    messages.success(request, f"{person} {'can now' if 'records.edit' in granted else 'can no longer'} edit records.")
    return redirect(person)


@require_POST
def user_unlock(request, pk):
    demand(request.user, "users.manage")
    with transaction.atomic():
        person = get_object_or_404(User.objects.select_for_update(), pk=pk)
        person.failed_logins, person.locked_until = 0, None
        person.save(update_fields=["failed_logins", "locked_until"])
        record(request.user, "account_unlocked", person)
    messages.success(request, f"{person} can log in again.")
    return redirect(person)
