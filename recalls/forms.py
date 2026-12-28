from django import forms

from catalog.models import Location
from core.forms import text


class FlagForm(forms.Form):
    location = forms.ModelChoiceField(
        Location.objects.none(), label="Location where it was found",
        error_messages={"required": "Choose the location where the issue was found."})
    reason = text("What is wrong", error_messages={"required": "Describe the suspected issue."})

    def __init__(self, *args, batch, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = Location.objects.filter(balances__batch=batch)


class DecideForm(forms.Form):
    action = forms.ChoiceField(label="Decision", widget=forms.RadioSelect, choices=[
        ("confirm", "Confirm the recall"), ("release", "Release the batch, it is safe")])
    reason = text("Reason")
    evidence = text("Evidence", required=False, help_text="Needed to release the batch")


class ReverseForm(forms.Form):
    reviewed = forms.BooleanField(label="I have reviewed the affected stock at every location")
    reason = text("Reason")
    evidence = text("Evidence")


class NoteForm(forms.Form):
    text = text("Add a note", rows=2)


class ArchiveForm(forms.Form):
    reason = forms.CharField(max_length=300)
