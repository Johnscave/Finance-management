from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

LEAD_CHOICES = [
    (48, "2 days before"), (24, "1 day before"), (12, "12 hours before"),
    (6, "6 hours before"), (3, "3 hours before"),
]


class Frequency(models.TextChoices):
    WEEKLY = "weekly", "Weekly"
    MONTHLY = "monthly", "Monthly"
    YEARLY = "yearly", "Yearly"


class RegularPayment(models.Model):

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="regular_payments")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", on_delete=models.CASCADE,
                                        related_name="regular_payments")
    name = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.CharField(max_length=3, default="INR")
    frequency = models.CharField(max_length=8, choices=Frequency.choices, default=Frequency.MONTHLY)
    category = models.ForeignKey("finance.Category", on_delete=models.PROTECT, related_name="regular_payments")
    next_due_date = models.DateField()
    anchor_day = models.PositiveSmallIntegerField(default=1, editable=False) 
    reminder_lead_hours = models.PositiveSmallIntegerField(choices=LEAD_CHOICES, default=24)
    is_active = models.BooleanField(default=True)
    last_paid_date = models.DateField(null=True, blank=True, editable=False)
    previous_due_date = models.DateField(null=True, blank=True, editable=False)
    previous_last_paid_date = models.DateField(null=True, blank=True, editable=False)
    last_paid_transaction = models.ForeignKey(
    "finance.Transaction",
    null=True,
    blank=True,
    on_delete=models.SET_NULL,
    related_name="regular_payment_records"
)
    last_alerted_due = models.DateField(null=True, blank=True, editable=False)  
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_due_date", "name"]
        indexes = [models.Index(fields=["finance_profile", "is_active", "next_due_date"]),
                   models.Index(fields=["user", "is_active", "next_due_date"])]

    def save(self, *args, **kwargs):
        if kwargs.get("update_fields") is None and self.next_due_date:
            self.anchor_day = self.next_due_date.day  
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.get_frequency_display()})"
