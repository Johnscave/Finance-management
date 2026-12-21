from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

hex_color_validator = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Enter a colour like #4F46E5.")
MONEY = dict(max_digits=12, decimal_places=2)  


class Kind(models.TextChoices):
    EXPENSE = "expense", "Expense"
    INCOME = "income", "Income"
    SAVINGS = "savings", "Savings"


class Category(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=40)
    color = models.CharField(max_length=7, default="#6366F1", validators=[hex_color_validator])
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "name"]
        verbose_name_plural = "categories"
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="uniq_category_user_name")]
        indexes = [models.Index(fields=["user", "kind"])]

    def __str__(self):
        return self.name


class Transaction(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", on_delete=models.CASCADE,
                                        related_name="transactions")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="transactions")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE)
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    currency = models.CharField(max_length=3, default="INR")
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-time", "-id"]
        indexes = [
            models.Index(fields=["finance_profile", "kind", "date"]),
            models.Index(fields=["user", "date"]),
            models.Index(fields=["category", "date"]),
        ]

    def clean(self):
        if self.category_id and self.kind and self.category.kind != self.kind:
            raise ValidationError({"category": "Category type does not match the transaction type."})

    def __str__(self):
        return f"{self.kind} {self.amount} on {self.date}"


class Budget(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="budgets")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", on_delete=models.CASCADE,
                                        related_name="budgets")
    name = models.CharField(max_length=80)
    amount = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **MONEY)
    currency = models.CharField(max_length=3, default="INR")
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "-id"]
        indexes = [models.Index(fields=["finance_profile", "is_active", "start_date", "end_date"])]
        constraints = [models.CheckConstraint(condition=models.Q(end_date__gte=models.F("start_date")),
                                              name="budget_end_after_start")]

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date must be on or after the start date."})

    @property
    def total_days(self) -> int:
        return (self.end_date - self.start_date).days + 1

    def __str__(self):
        return f"{self.name} ({self.start_date} → {self.end_date})"


class SpendingInsight(models.Model):

    class Severity(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="insights")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", on_delete=models.CASCADE, related_name="insights")
    key = models.CharField(max_length=80)
    kind = models.CharField(max_length=24)   
    severity = models.CharField(max_length=8, choices=Severity.choices, default=Severity.INFO)
    title = models.CharField(max_length=120)
    message = models.TextField(max_length=500)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["finance_profile", "-created_at"])]

    def __str__(self):
        return f"{self.kind}: {self.title}"
