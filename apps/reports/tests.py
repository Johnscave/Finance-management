from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Category, Transaction
from apps.reports.models import ReportExport

User = get_user_model()


class ReportTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = User.objects.create_user("a@example.com", "pw-Str0ng-123!", first_name="A")
        self.b = User.objects.create_user("b@example.com", "pw-Str0ng-123!", first_name="B")
        for u, note in [(self.a, "=HYPERLINK(\"x\")"), (self.b, "SECRET-B")]:
            Transaction.objects.create(
                user=u, finance_profile=get_active_finance_profile(u), category=Category.objects.get(user=u, name="Groceries"),
                kind="expense", amount=Decimal("250.00"), date=date.today(), note=note)

    def get(self, fmt):
        self.client.force_login(self.a)
        return self.client.post(reverse("reports:report_download"), {"period": "yearly", "format": fmt})

    def test_all_formats_download(self):
        for fmt, prefix in [("csv", b"\xef\xbb\xbf"), ("txt", b"FINSIGHT"), ("pdf", b"%PDF"), ("xlsx", b"PK"), ("docx", b"PK")]:
            r = self.get(fmt)
            self.assertEqual(r.status_code, 200, fmt)
            self.assertTrue(r.content.startswith(prefix), fmt)
            self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(ReportExport.objects.filter(user=self.a).count(), 5)

    def test_report_never_contains_other_users_data(self):
        self.assertNotIn(b"SECRET-B", self.get("txt").content)
        self.assertNotIn(b"SECRET-B", self.get("csv").content)

    def test_csv_formula_injection_neutralised(self):
        self.assertIn(b"'=HYPERLINK", self.get("csv").content)

    def test_requires_login_and_post(self):
        self.client.logout()
        self.assertEqual(self.client.post(reverse("reports:report_download"), {}).status_code, 302)
        self.client.force_login(self.a)
        self.assertEqual(self.client.get(reverse("reports:report_download")).status_code, 405)

    def test_txt_contains_required_sections(self):
        body = self.get("txt").content.decode()
        for s in ("Income", "Expenses", "Savings", "Profit / Loss", "Budget", "Remaining budget",
                  "CATEGORY BREAKDOWN", "MAJOR EXPENSES", "SPENDING INSIGHTS", "UPCOMING RECURRING PAYMENTS"):
            self.assertIn(s, body)
