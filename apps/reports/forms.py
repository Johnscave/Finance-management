from django import forms

from apps.finance.services.periods import PERIOD_CHOICES

from .models import ReportExport


class ReportForm(forms.Form):
    period = forms.ChoiceField(choices=PERIOD_CHOICES, initial="monthly")
    start = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    format = forms.ChoiceField(choices=ReportExport.Format.choices)
