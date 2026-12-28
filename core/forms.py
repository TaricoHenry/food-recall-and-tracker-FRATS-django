from django import forms

DATE = lambda: forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")  # noqa: E731


class QuantityInput(forms.DecimalField):
    def __init__(self, **kwargs):
        kwargs.setdefault("max_digits", 14)
        kwargs.setdefault("decimal_places", 3)
        kwargs.setdefault("widget", forms.NumberInput(attrs={"step": "any", "inputmode": "decimal"}))
        kwargs["error_messages"] = {"invalid": "Enter a number.", **kwargs.get("error_messages", {})}
        super().__init__(**kwargs)


def text(label, required=True, rows=3, **kwargs):
    return forms.CharField(label=label, required=required, widget=forms.Textarea(attrs={"rows": rows}), **kwargs)


def user_locations(user):
    from catalog.models import Location

    rows = Location.objects.active()
    return rows.filter(pk__in=user.location_ids) if user.location_ids else rows
