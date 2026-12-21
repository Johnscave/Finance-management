from django import forms

from .models import Budget, Category, Kind, Transaction


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "color", "kind"]
        widgets = {"color": forms.TextInput(attrs={"type": "color"})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if self.instance.pk and self.instance.is_default:
            for f in ("name", "kind"):
                self.fields[f].disabled = True

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Category.objects.filter(user=self.user, name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("You already have a category with this name.")
        return name

    def clean_color(self):
        return self.cleaned_data["color"].upper()


class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ["kind", "category", "amount", "date", "time", "note"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "time": forms.TimeInput(attrs={"type": "time"}),
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "note": forms.TextInput(attrs={"placeholder": "What was this for? (optional)"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["category"].queryset = Category.objects.filter(user=user)
        self.fields["category"].empty_label = "Select a category"

    def clean(self):
        cleaned = super().clean()
        cat, kind = cleaned.get("category"), cleaned.get("kind")
        if cat and kind and cat.kind != kind:
            self.add_error("category", f"“{cat.name}” is a {cat.get_kind_display().lower()} category.")
        return cleaned


class BudgetForm(forms.ModelForm):
    class Meta:
        model = Budget
        fields = ["name", "amount", "start_date", "end_date", "is_active"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "name": forms.TextInput(attrs={"placeholder": "e.g. October budget, Q4 plan"}),
        }

    def clean(self):
        cleaned = super().clean()
        s, e = cleaned.get("start_date"), cleaned.get("end_date")
        if s and e and e < s:
            self.add_error("end_date", "End date must be on or after the start date.")
        return cleaned


class TransactionFilterForm(forms.Form):
    q = forms.CharField(required=False)
    kind = forms.ChoiceField(required=False, choices=[("", "All types"), *Kind.choices])
    category = forms.IntegerField(required=False)
