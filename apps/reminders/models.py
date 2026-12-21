from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.payments.models import LEAD_CHOICES


class Reminder(models.Model):

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminders")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", on_delete=models.CASCADE, related_name="reminders")
    title = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                 validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.CharField(max_length=3, default="INR")
    due_date = models.DateField()
    due_time = models.TimeField(null=True, blank=True, help_text="Optional. Defaults to 09:00.")
    lead_hours = models.PositiveSmallIntegerField(choices=LEAD_CHOICES, default=24)
    is_done = models.BooleanField(default=False)
    alerted_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_done", "due_date", "id"]
        indexes = [models.Index(fields=["user", "is_done", "due_date"]),
                   models.Index(fields=["finance_profile", "is_done", "due_date"])]

    def __str__(self):
        return f"{self.title} ({self.due_date})"
