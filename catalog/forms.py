from django import forms

from .models import Customer, Location, Product, Supplier


class Strip:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs["rows"] = 3


class ProductForm(Strip, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["sku", "name", "unit", "storage_notes", "expiry_required", "is_active"]

    def clean_sku(self):
        sku = self.cleaned_data["sku"]
        self.existing = Product.objects.filter(sku=sku).exclude(pk=self.instance.pk).first()
        if self.existing:
            raise forms.ValidationError(f"This SKU already belongs to {self.existing}.")
        return sku

    def clean_unit(self):
        unit = self.cleaned_data["unit"]
        if self.instance.pk and "unit" in self.changed_data and self.instance.batches.exists():
            raise forms.ValidationError("Stock has already been recorded in this unit, so it can't be changed.")
        return unit


class SupplierForm(Strip, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_name", "phone", "email", "address", "is_active"]


class LocationForm(Strip, forms.ModelForm):
    class Meta:
        model = Location
        fields = ["name", "address", "is_active"]


class CustomerForm(Strip, forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "contact_name", "phone", "email", "delivery_address", "delivery_notes", "is_active"]
