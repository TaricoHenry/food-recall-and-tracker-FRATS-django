from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password

from .models import User
from .permissions import GRANTABLE, PERMISSIONS


class LoginForm(AuthenticationForm):
    error_messages = {
        "invalid_login": "That user name and password don't match, or the account is locked. "
                         "An account locks for 15 minutes after 5 failed attempts.",
        "inactive": "This account is inactive.",
    }


class UserForm(forms.ModelForm):
    extra_permissions = forms.MultipleChoiceField(
        required=False, label="Extra permissions", widget=forms.CheckboxSelectMultiple,
        choices=[(p, PERMISSIONS[p].capitalize()) for p in GRANTABLE], help_text="Granted on top of the role")
    password = forms.CharField(
        label="Temporary password", required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="The user must change it at their next login")

    class Meta:
        model = User
        fields = ["username", "full_name", "role", "locations", "extra_permissions", "is_active", "password"]
        widgets = {"locations": forms.CheckboxSelectMultiple}
        labels = {"username": "User name"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["full_name"].required = True
        self.fields["is_active"].help_text = "Accounts are never deleted, so the history keeps its names"
        if not self.instance.pk:
            self.fields["password"].required = True
        else:
            self.fields["password"].label = "New temporary password"
            self.fields["password"].help_text = "Leave empty to keep the current one"

    def clean_password(self):
        value = self.cleaned_data["password"]
        if value:
            validate_password(value, self.instance)
        return value
