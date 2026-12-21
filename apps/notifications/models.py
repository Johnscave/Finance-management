from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Kind(models.TextChoices):
        EXPENSE = "expense", "Transaction"
        BUDGET = "budget", "Budget"
        PAYMENT = "payment", "Payment"
        REMINDER = "reminder", "Reminder"
        PROFILE = "profile", "Profile"
        SYSTEM = "system", "System"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", null=True, blank=True,
                                        on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.SYSTEM)
    title = models.CharField(max_length=120)
    message = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "is_read", "-created_at"])]

    def __str__(self):
        return f"{self.kind}: {self.title}"
