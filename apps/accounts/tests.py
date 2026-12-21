import io
import zipfile
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from unittest.mock import patch

from apps.accounts.currencies import (
    EXCHANGE_RATE_CACHE_KEY,
    ExchangeRateError,
    convert_amount,
    format_amount,
    format_converted_amount,
    get_exchange_rate,
    sum_converted,
)
from apps.accounts.services import get_active_finance_profile
from apps.analytics.services import handoff
from apps.finance.models import Budget, Category, Transaction
from apps.finance.services.budgets import budget_status, prorated_budget_with_currency
from apps.finance.services.summary import build_summary
from apps.payments.models import RegularPayment
from apps.reminders.services.upcoming import build_upcoming
from apps.reports.data import build_report

User = get_user_model()
PW = "pw-Str0ng-123!"


class CurrencyFormatTests(TestCase):
    def test_indian_grouping_and_other_currencies(self):
        self.assertEqual(format_amount(Decimal("1234567.5"), "INR"), "₹12,34,567.50")
        self.assertEqual(format_amount(Decimal("1234567.5"), "USD"), "$1,234,567.50")
        self.assertEqual(format_amount(Decimal("-90"), "EUR"), "-€90.00")


class SettingsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.u = User.objects.create_user("a@example.com", PW, first_name="A")
        self.fp = get_active_finance_profile(self.u)
        Transaction.objects.create(user=self.u, finance_profile=self.fp, category=Category.objects.get(user=self.u, name="Groceries"),
                                   kind="expense", amount=Decimal("10"), date=date.today(), note="milk")
        self.client.force_login(self.u)
        self.url = reverse("accounts:settings")

    def test_currency_change_is_per_profile(self):
        cache.set(EXCHANGE_RATE_CACHE_KEY, {"INR": Decimal("85.00"), "USD": Decimal("1.00")}, 3600)
        self.client.post(self.url, {"action": "currency", "cur-currency": "USD"})
        self.fp.refresh_from_db()
        self.assertEqual(self.fp.currency, "USD")

    def test_email_change_requires_password(self):
        self.client.post(self.url, {"action": "email", "email-new_email": "new@example.com", "email-password": "wrong"})
        self.u.refresh_from_db()
        self.assertEqual(self.u.email, "a@example.com")
        self.client.post(self.url, {"action": "email", "email-new_email": "new@example.com", "email-password": PW})
        self.u.refresh_from_db()
        self.assertEqual(self.u.email, "new@example.com")

    def test_password_change_keeps_session(self):
        r = self.client.post(self.url, {"action": "password", "pw-old_password": PW,
                                        "pw-new_password1": "An0ther-Str0ng-pw!", "pw-new_password2": "An0ther-Str0ng-pw!"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password("An0ther-Str0ng-pw!"))

    def test_export_contains_only_own_data(self):
        other = User.objects.create_user("b@example.com", PW, first_name="B")
        Transaction.objects.create(user=other, finance_profile=get_active_finance_profile(other),
                                   category=Category.objects.get(user=other, name="Groceries"), kind="expense",
                                   amount=Decimal("5"), date=date.today(), note="SECRET-B")
        r = self.client.get(reverse("accounts:export_data"))
        z = zipfile.ZipFile(io.BytesIO(r.content))
        text = z.read("transactions.csv").decode()
        self.assertIn("milk", text)
        self.assertNotIn("SECRET-B", text)

    def test_delete_data_needs_confirmation(self):
        self.client.post(self.url, {"action": "delete_data", "dd-confirm": "nope"})
        self.assertEqual(Transaction.objects.filter(user=self.u).count(), 1)
        self.client.post(self.url, {"action": "delete_data", "dd-confirm": "DELETE"})
        self.assertEqual(Transaction.objects.filter(user=self.u).count(), 0)
        self.assertTrue(User.objects.filter(pk=self.u.pk).exists())

    def test_delete_account(self):
        self.client.post(self.url, {"action": "delete_account", "da-confirm_email": "a@example.com", "da-password": PW})
        self.assertFalse(User.objects.filter(pk=self.u.pk).exists())

    def test_theme_endpoint_validates(self):
        self.assertEqual(self.client.post(reverse("accounts:set_theme"), {"theme": "dark"}).status_code, 200)
        self.assertEqual(self.client.post(reverse("accounts:set_theme"), {"theme": "<script>"}).status_code, 400)
        self.u.profile.refresh_from_db()
        self.assertEqual(self.u.profile.theme, "dark")

    def test_security_headers(self):
        r = self.client.get(reverse("finance:dashboard"))
        self.assertIn("nonce-", r["Content-Security-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", r["Content-Security-Policy"])

    def test_all_sidebar_pages_render(self):
        for name in ["accounts:profile", "finance:dashboard", "analytics:charts", "finance:expense_list",
                     "finance:budget_list", "reminders:reminders", "payments:regular_payments", "accounts:settings",
                     "finance:insights", "reports:report_list", "finance:category_list"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)


SAMPLE_RATES = {
    "USD": Decimal("1.00"),
    "INR": Decimal("90.00"),
    "EUR": Decimal("0.90"),
    "GBP": Decimal("0.80"),
    "JPY": Decimal("150.00"),
    "AUD": Decimal("1.50"),
    "CAD": Decimal("1.40"),
    "SGD": Decimal("1.30"),
    "AED": Decimal("3.67"),
    "CNY": Decimal("7.00"),
}


class CurrencyConversionTests(TestCase):
    def setUp(self):
        cache.clear()
        cache.set(EXCHANGE_RATE_CACHE_KEY, SAMPLE_RATES, 3600)
        self.u = User.objects.create_user("fx@example.com", PW, first_name="FX")
        self.fp = get_active_finance_profile(self.u)
        self.cat = Category.objects.get(user=self.u, name="Groceries")
        self.inc_cat = Category.objects.filter(user=self.u, kind="income").first()
        today = date.today()
        self.tx = Transaction.objects.create(
            user=self.u, finance_profile=self.fp, category=self.cat,
            kind="expense", amount=Decimal("10000.00"), currency="INR", date=today, note="rent-eq",
        )
        self.inc = Transaction.objects.create(
            user=self.u, finance_profile=self.fp, category=self.inc_cat,
            kind="income", amount=Decimal("20000.00"), currency="INR", date=today, note="salary",
        )
        self.budget = Budget.objects.create(
            user=self.u, finance_profile=self.fp, name="Monthly",
            amount=Decimal("30000.00"), currency="INR",
            start_date=today.replace(day=1), end_date=today,
        )
        self.rp = RegularPayment.objects.create(
            user=self.u, finance_profile=self.fp, name="Internet",
            amount=Decimal("1800.00"), currency="INR", frequency="monthly",
            category=self.cat, next_due_date=today,
        )
        self.client.force_login(self.u)

    def _switch(self, code):
        return self.client.post(reverse("accounts:settings"), {"action": "currency", "cur-currency": code})

    def test_inr_to_usd_conversion(self):
        self.assertEqual(convert_amount(Decimal("10000.00"), "INR", "USD"), Decimal("111.11"))
        self.assertEqual(format_converted_amount(Decimal("10000.00"), "INR", "USD"), "$111.11")

    def test_inr_to_eur_conversion(self):
        self.assertEqual(convert_amount(Decimal("10000.00"), "INR", "EUR"), Decimal("100.00"))
        self.assertEqual(format_converted_amount(Decimal("10000.00"), "INR", "EUR"), "€100.00")

    def test_jpy_precision_rounding(self):
        self.assertEqual(convert_amount(Decimal("900.00"), "INR", "JPY"), Decimal("1500"))
        self.assertEqual(format_amount(Decimal("1500"), "JPY"), "¥1,500")

    def test_switch_back_and_multiple_switches_no_compounding(self):
        for code, expected in [("USD", "$111.11"), ("EUR", "€100.00"), ("GBP", "£88.89"), ("INR", "₹10,000.00")]:
            self._switch(code)
            self.fp.refresh_from_db()
            self.assertEqual(self.fp.currency, code)
            resp = self.client.get(reverse("finance:expense_list"))
            self.assertContains(resp, expected)
            self.tx.refresh_from_db()
            self.budget.refresh_from_db()
            self.assertEqual(self.tx.amount, Decimal("10000.00"))
            self.assertEqual(self.tx.currency, "INR")
            self.assertEqual(self.budget.amount, Decimal("30000.00"))
            self.assertEqual(self.budget.currency, "INR")

    def test_settings_persistence_across_requests(self):
        self._switch("EUR")
        self.client.get(reverse("finance:dashboard"))
        resp = self.client.get(reverse("accounts:settings"))
        self.assertContains(resp, 'value="EUR" selected')
        self.fp.refresh_from_db()
        self.assertEqual(self.fp.currency, "EUR")

    def test_application_wide_consistency(self):
        self._switch("EUR")
        self.fp.refresh_from_db()
        today = date.today()

        dash = self.client.get(reverse("finance:dashboard"))
        self.assertContains(dash, "€100.00")   # expense
        self.assertContains(dash, "€200.00")   # income
        self.assertContains(dash, "€300.00")   # budget

        b_page = self.client.get(reverse("finance:budget_list"))
        self.assertContains(b_page, "€300.00")
        self.assertContains(b_page, "€100.00")
        self.assertContains(b_page, "€200.00")

        p_page = self.client.get(reverse("payments:regular_payments"))
        self.assertContains(p_page, "€18.00")

        upcoming = build_upcoming(self.u, self.fp, today, 30)
        self.assertEqual(upcoming[0].amount, Decimal("18.00"))
        self.assertEqual(upcoming[0].currency, "EUR")

        report = build_report(self.u, self.fp, today.replace(day=1), today, today)
        self.assertEqual(report.currency, "EUR")
        self.assertEqual(report.expenses, Decimal("100.00"))
        self.assertEqual(report.income, Decimal("200.00"))
        self.assertEqual(report.budget, Decimal("300.00"))

        tok = handoff.make_access_token(self.u, self.fp)
        api = self.client.get(reverse("analytics:data"), HTTP_AUTHORIZATION=f"Bearer {tok}").json()
        self.assertEqual(api["profile"]["currency"], "EUR")
        self.assertEqual(api["profile"]["symbol"], "€")
        self.assertEqual(api["budgets"][0]["amount"], "300.00")

        st = budget_status(self.budget, today=today)
        self.assertEqual(st.amount, Decimal("300.00"))
        self.assertEqual(st.spent, Decimal("100.00"))
        self.assertEqual(st.currency, "EUR")

        b_amt, b_cur, b_err = prorated_budget_with_currency(self.u, self.fp, today.replace(day=1), today)
        self.assertEqual((b_amt, b_cur, b_err), (Decimal("300.00"), "EUR", False))
        summary = build_summary(self.u, self.fp, today.replace(day=1), today, b_amt, budget_currency=b_cur)
        self.assertEqual(summary.currency, "EUR")
        self.assertEqual(summary.spent, Decimal("100.00"))

    def test_new_records_capture_active_profile_currency(self):
        self._switch("USD")
        self.client.post(reverse("finance:transaction_add"), {
            "kind": "expense", "category": self.cat.pk, "amount": "25.00", "date": date.today().isoformat(),
        })
        new_tx = Transaction.objects.exclude(pk__in=[self.tx.pk, self.inc.pk]).get()
        self.assertEqual(new_tx.currency, "USD")
        self.assertEqual(new_tx.amount, Decimal("25.00"))

    def test_mixed_currency_sum(self):
        total, cur, err = sum_converted([(Decimal("9000.00"), "INR"), (Decimal("100.00"), "USD")], "EUR")
        self.assertFalse(err)
        self.assertEqual(cur, "EUR")
        self.assertEqual(total, Decimal("180.00"))

    def test_api_failure_does_not_relabel_amounts(self):
        cache.clear()
        with patch("apps.accounts.currencies.urllib.request.urlopen", side_effect=OSError("down")):
            self._switch("USD")
            self.fp.refresh_from_db()
            self.assertEqual(self.fp.currency, "INR")

            # Simulate profile already set to USD while rates are unavailable
            self.fp.currency = "USD"
            self.fp.save(update_fields=["currency"])

            dash = self.client.get(reverse("finance:dashboard"))
            self.assertContains(dash, "₹10,000.00")
            self.assertNotContains(dash, "$10,000.00")

            exp = self.client.get(reverse("finance:expense_list"))
            self.assertContains(exp, "₹10,000.00")
            self.assertNotContains(exp, "$10,000.00")

            bud = self.client.get(reverse("finance:budget_list"))
            self.assertContains(bud, "₹30,000.00")
            self.assertNotContains(bud, "$30,000.00")

            self.assertEqual(format_converted_amount(Decimal("10000.00"), "INR", "USD"), "₹10,000.00")

    def test_invalid_exchange_rate_validation(self):
        cache.clear()
        with self.assertRaises(ExchangeRateError):
            get_exchange_rate("INR", "ZZZ")
        with self.assertRaises(ExchangeRateError):
            get_exchange_rate("INR", "USD", rates={"INR": Decimal("0"), "USD": Decimal("1")})
        with self.assertRaises(ExchangeRateError):
            get_exchange_rate("INR", "USD", rates={"INR": Decimal("-90"), "USD": Decimal("1")})
        with self.assertRaises(ExchangeRateError):
            get_exchange_rate("INR", "USD", rates={"USD": Decimal("1")})
