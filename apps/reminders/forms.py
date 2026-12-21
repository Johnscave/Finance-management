from django import forms

from .models import Reminder


class ReminderForm(forms.ModelForm):
    class Meta:
        model = Reminder
        fields = ["title", "amount", "due_date", "due_time", "lead_hours"]
        widgets = {
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "due_time": forms.TimeInput(attrs={"type": "time"}),
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "title": forms.TextInput(attrs={"placeholder": "e.g. College fee, Visa renewal"}),
        }
        labels = {"lead_hours": "Alert me"}
