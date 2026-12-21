from django.conf import settings
from django.db import models


class ReportExport(models.Model):

    class Format(models.TextChoices):
        CSV = "csv", "CSV"
        XLSX = "xlsx", "Excel (XLSX)"
        DOCX = "docx", "Word (DOCX)"
        TXT = "txt", "Text (TXT)"
        PDF = "pdf", "PDF"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="report_exports")
    finance_profile = models.ForeignKey("accounts.FinanceProfile", null=True, on_delete=models.SET_NULL,
                                        related_name="+")
    fmt = models.CharField(max_length=4, choices=Format.choices)
    period_start = models.DateField()
    period_end = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]
