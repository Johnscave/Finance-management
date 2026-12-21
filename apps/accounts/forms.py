from django import forms

from .currencies import CURRENCY_CHOICES
from .models import FinanceProfile
from .validators import validate_profile_photo


class SignupForm(forms.Form):

    first_name = forms.CharField(max_length=150, label="Full name",
                                 widget=forms.TextInput(attrs={"placeholder": "Your name", "autocomplete": "name"}))

    def signup(self, request, user):
        user.first_name = self.cleaned_data["first_name"].strip()
        user.save(update_fields=["first_name"])


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=150, label="Name")
    last_name = forms.CharField(max_length=150, required=False)
    photo = forms.ImageField(required=False, validators=[validate_profile_photo],
                             widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}))
    remove_photo = forms.BooleanField(required=False, label="Remove current photo")
    default_currency = forms.ChoiceField(choices=CURRENCY_CHOICES, label="Default currency for new profiles")

    def save(self, user):
        profile = user.profile
        user.first_name = self.cleaned_data["first_name"].strip()
        user.last_name = self.cleaned_data["last_name"].strip()
        user.save(update_fields=["first_name", "last_name"])
        profile.default_currency = self.cleaned_data["default_currency"]
        new_photo = self.cleaned_data.get("photo")
        if (new_photo or self.cleaned_data.get("remove_photo")) and profile.photo:
            profile.photo.delete(save=False)  # don't leave orphaned files
        if new_photo:
            profile.photo = new_photo
        profile.save()


class FinanceProfileForm(forms.ModelForm):
    class Meta:
        model = FinanceProfile
        fields = ["name", "currency"]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = FinanceProfile.objects.filter(user=self.user, name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("You already have a profile with this name.")
        return name


class EmailChangeForm(forms.Form):
    new_email = forms.EmailField(label="New email")
    password = forms.CharField(label="Current password", widget=forms.PasswordInput, required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not user.has_usable_password():           
            self.fields.pop("password")

    def clean_new_email(self):
        from .models import User
        email = self.cleaned_data["new_email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("That email is already in use.")
        return email

    def clean(self):
        cleaned = super().clean()
        if "password" in self.fields and not self.user.check_password(cleaned.get("password", "")):
            self.add_error("password", "Incorrect password.")
        return cleaned


class CurrencyForm(forms.Form):
    currency = forms.ChoiceField(choices=CURRENCY_CHOICES, label="Currency for the active finance profile")


class DeleteDataForm(forms.Form):
    confirm = forms.CharField(label="Type DELETE to confirm")

    def clean_confirm(self):
        if self.cleaned_data["confirm"].strip() != "DELETE":
            raise forms.ValidationError("Type DELETE exactly to confirm.")
        return "DELETE"


class DeleteAccountForm(forms.Form):
    confirm_email = forms.EmailField(label="Type your email to confirm")
    password = forms.CharField(label="Password", widget=forms.PasswordInput, required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not user.has_usable_password():
            self.fields.pop("password")

    def clean(self):
        cleaned = super().clean()
        if (cleaned.get("confirm_email") or "").lower() != self.user.email.lower():
            self.add_error("confirm_email", "That doesn't match your account email.")
        if "password" in self.fields and not self.user.check_password(cleaned.get("password", "")):
            self.add_error("password", "Incorrect password.")
        return cleaned
