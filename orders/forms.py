from decimal import Decimal, InvalidOperation

from django import forms

from catalog.models import Customer, Location, Product
from core.forms import DATE, QuantityInput, text, user_locations


class OrderForm(forms.Form):
    customer = forms.ModelChoiceField(Customer.objects.active())
    location = forms.ModelChoiceField(Location.objects.none(), label="Supplying warehouse")
    requested_date = forms.DateField(label="Requested delivery date", widget=DATE())
    notes = text("Notes", required=False, rows=2)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = user_locations(user)
        self.rows = [(None, "")]
        if self.is_bound:
            self.rows = list(zip(self.data.getlist("product"), self.data.getlist("quantity"))) or self.rows
        elif self.initial.get("rows"):
            self.rows = self.initial["rows"]

    def clean(self):
        data = super().clean()
        lines = []
        for number, (product_id, quantity) in enumerate(self.rows, 1):
            if not product_id and not quantity:
                continue
            product = Product.objects.active().filter(pk=product_id).first() if str(product_id).isdigit() else None
            if product is None:
                self.add_error(None, f"Line {number}: choose a product.")
                continue
            try:
                value = Decimal(quantity)
                if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -3 or value >= 10**11:
                    raise InvalidOperation
            except InvalidOperation:
                self.add_error(None, f"Line {number}: enter a quantity above zero for {product}.")
                continue
            lines.append((product, value))
        data["lines"] = lines
        return data


class QuantityForm(forms.Form):
    quantity = QuantityInput(label="New ordered quantity")


class CancelForm(forms.Form):
    reason = text("Reason", required=False, rows=2)


class ReturnForm(forms.Form):
    location = forms.ModelChoiceField(Location.objects.none(), label="Received back at")
    quantity = QuantityInput(label="Quantity returned")
    reason = text("Reason")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = user_locations(user)
