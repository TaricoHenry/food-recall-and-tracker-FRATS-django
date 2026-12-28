from django import forms
from django.utils import timezone

from catalog.models import Location, Product, Supplier
from core.forms import DATE, QuantityInput, text, user_locations

from .models import RestrictionDecision, StockRestriction
from .services import RESOLUTIONS


class UserForm(forms.Form):
    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        for name in getattr(self, "own_locations", ()):
            self.fields[name].queryset = user_locations(user)


class ReceiptForm(UserForm):
    own_locations = ["location"]
    supplier = forms.ModelChoiceField(Supplier.objects.active())
    product = forms.ModelChoiceField(Product.objects.active())
    supplier_code = forms.CharField(label="Supplier batch code", max_length=80, help_text="Exactly as printed, including leading zeros")
    quantity = QuantityInput(label="Quantity received", help_text="What actually arrived")
    unit = forms.CharField(max_length=30, help_text="Must match the product")
    expected_quantity = QuantityInput(label="Quantity expected", required=False, min_value=0, help_text="Optional. Any difference is noted")
    received_on = forms.DateField(label="Received date", widget=DATE(), initial=timezone.localdate)
    expiry_date = forms.DateField(required=False, widget=DATE(), help_text="If a required date is missing, the batch is put on hold")
    best_before_date = forms.DateField(required=False, widget=DATE())
    delivery_reference = forms.CharField(max_length=80)
    location = forms.ModelChoiceField(Location.objects.none(), label="Destination location")


class DatesForm(forms.Form):
    expiry_date = forms.DateField(required=False, widget=DATE())
    best_before_date = forms.DateField(required=False, widget=DATE())
    reason = text("Reason for the correction")


class LocationQuantityForm(UserForm):
    """Choose a location that holds this batch."""

    def __init__(self, *args, batch, **kwargs):
        super().__init__(*args, **kwargs)
        name = "source" if "source" in self.fields else "location"
        self.fields[name].queryset = user_locations(self.user).filter(balances__batch=batch)


class TransferForm(LocationQuantityForm):
    source = forms.ModelChoiceField(Location.objects.none(), label="From")
    destination = forms.ModelChoiceField(Location.objects.active(), label="To")
    quantity = QuantityInput()
    note = text("Note", required=False, rows=2)
    authorise_held = forms.BooleanField(required=False, label="I authorise moving this held batch")

    def __init__(self, *args, batch, **kwargs):
        super().__init__(*args, batch=batch, **kwargs)
        if batch.status == batch.Status.AVAILABLE or not self.user.can("stock.move_held"):
            del self.fields["authorise_held"]


class TransferReceiveForm(forms.Form):
    quantity = QuantityInput(label="Quantity received", min_value=0)
    damaged = QuantityInput(label="Of which damaged", min_value=0, initial=0, help_text="Damaged stock is kept apart for a manager")
    note = text("Note", required=False, rows=2)


class TransferResolveForm(forms.Form):
    resolution = forms.ChoiceField(choices=RESOLUTIONS.items(), widget=forms.RadioSelect)
    reason = text("Reason")


class AdjustmentForm(LocationQuantityForm):
    location = forms.ModelChoiceField(Location.objects.none())
    change = QuantityInput(help_text="Use a minus sign to take stock off, for example -3")
    reason = text("Reason")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = user_locations(self.user)


class DecisionForm(forms.Form):
    note = text("Note", required=False, rows=2, help_text="Needed if you reject")


class WithholdForm(LocationQuantityForm):
    location = forms.ModelChoiceField(Location.objects.none())
    kind = forms.ChoiceField(label="Mark as", choices=[c for c in StockRestriction.Kind.choices if c[0] != "returned"])
    quantity = QuantityInput()
    reason = text("Reason")


class RestrictionForm(forms.Form):
    action = forms.ChoiceField(choices=RestrictionDecision.Action.choices, widget=forms.RadioSelect)
    quantity = QuantityInput()
    reason = text("Reason")
    evidence = text("Evidence", help_text="For example the inspection result, lab reference or supplier letter")
