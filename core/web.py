import uuid

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import redirect, render

from .errors import AlreadyRecorded, RuleError
from .models import SubmittedRequest

RETRYABLE = {1205, 1213}  # lock wait timeout, deadlock


def once(request, action, perform):
    """Run `perform` in one transaction, exactly once per form token."""
    try:
        token = uuid.UUID(request.POST.get("token", ""))
    except ValueError:
        raise RuleError("This form is missing its request number. Reload the page and try again.")
    for attempt in range(3):
        try:
            with transaction.atomic():
                try:
                    with transaction.atomic():
                        row = SubmittedRequest.objects.create(token=token, user=request.user, action=action)
                except IntegrityError:
                    done = SubmittedRequest.objects.get(token=token)
                    raise AlreadyRecorded(done.result_url if done.user_id == request.user.pk else "")
                result = perform()
                row.result_url = result.get_absolute_url()
                row.save(update_fields=["result_url"])
                return result
        except OperationalError as exc:
            if exc.args[0] not in RETRYABLE or attempt == 2:
                raise


def already_recorded(request, exc):
    messages.warning(request, "This has already been recorded. Nothing was recorded a second time.")
    return redirect(exc.url or "dashboard")


def action_page(request, form_class, perform, *, action, title, success, template="form.html", initial=None,
                form_kwargs=None, **context):
    """Show a form; on a valid submit run `perform(cleaned_data)` once and go to the resulting record."""
    form = form_class(request.POST or None, initial=initial, **(form_kwargs or {}))
    if request.method == "POST" and form.is_valid():
        try:
            result = once(request, action, lambda: perform(form.cleaned_data))
        except AlreadyRecorded as exc:
            return already_recorded(request, exc)
        except RuleError as exc:
            form.add_error(exc.field if exc.field in form.fields else None, exc.message)
        else:
            messages.success(request, success(result) if callable(success) else success)
            return redirect(result)
    status = 422 if request.method == "POST" else 200
    return render(request, template, {"form": form, "title": title, **context}, status=status)


def button_action(request, perform, *, action, success, back):
    """For one-button actions (POST only)."""
    try:
        result = once(request, action, perform)
    except AlreadyRecorded as exc:
        return already_recorded(request, exc)
    except RuleError as exc:
        messages.error(request, exc.message)
        return redirect(back)
    messages.success(request, success(result) if callable(success) else success)
    return redirect(result)


def paged(request, queryset, per_page=30):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))
