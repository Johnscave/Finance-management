from django import forms

from apps.finance.models import Category, Kind

from .models import RegularPayment


class RegularPaymentForm(forms.ModelForm):
    class Meta:
        model = RegularPayment
        fields = ["name", "amount", "frequency", "category", "next_due_date", "reminder_lead_hours", "is_active"]
        widgets = {
            "next_due_date": forms.DateInput(attrs={"type": "date"}),
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "name": forms.TextInput(attrs={"placeholder": "e.g. Rent, Netflix, Tuition, Car EMI"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(user=user, kind=Kind.EXPENSE)
        self.fields["reminder_lead_hours"].label = "Remind me"
