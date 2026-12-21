from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from google.genai import errors as genai_errors

from apps.accounts.models import FinanceProfile
from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Budget, Category, Kind, Transaction
from apps.finance.services.chatbot import MAX_HISTORY_ITEMS

User = get_user_model()
PW = "pw-Str0ng-123!"


def _make_user(email: str, first_name: str = "Alex"):
    u = User.objects.create_user(email, PW, first_name=first_name)
    return u, get_active_finance_profile(u)


class RebrandingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.fp = _make_user("brand@example.com", "Alex")

    def test_login_and_signup_show_finsight_and_hide_finly(self):
        for name in ("account_login", "account_signup"):
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode()
            self.assertIn("Finsight", html)
            self.assertNotIn("Finora", html)
            self.assertNotIn("finly-root", html)
            self.assertNotIn("Ask Finly", html)
            self.assertNotIn("finly.js", html)

    def test_authenticated_pages_show_finsight_and_finly(self):
        self.client.force_login(self.user)
        pages = [
            "accounts:profile",
            "finance:dashboard",
            "analytics:charts",
            "finance:expense_list",
            "finance:budget_list",
            "reminders:reminders",
            "payments:regular_payments",
            "accounts:settings",
            "finance:insights",
            "reports:report_list",
            "finance:category_list",
        ]
        api_url = reverse("finance:chatbot_api")
        for name in pages:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)
            html = resp.content.decode()
            self.assertIn("Finsight", html, name)
            self.assertIn("Ask Finly", html, name)
            self.assertIn("Finly AI Assistant", html, name)
            self.assertIn("Hi! I'm Finly, your personal finance assistant.", html, name)
            self.assertIn(api_url, html, name)
            self.assertIn("finly.css", html, name)
            self.assertIn("finly.js", html, name)
            self.assertNotIn("Finora", html, name)

    def test_export_zip_filename_uses_finsight(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("accounts:export_data"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn('filename="finsight-export-', resp["Content-Disposition"])

    def test_report_filenames_and_branding_use_finsight(self):
        self.client.force_login(self.user)
        for fmt in ("csv", "txt", "pdf", "xlsx", "docx"):
            resp = self.client.post(reverse("reports:report_download"), {"period": "yearly", "format": fmt})
            self.assertEqual(resp.status_code, 200, fmt)
            self.assertIn('filename="finsight-', resp["Content-Disposition"], fmt)
            if fmt in ("csv", "txt"):
                self.assertIn("finsight", resp.content.decode().lower(), fmt)
                self.assertNotIn("finora", resp.content.decode().lower(), fmt)

    def test_streamlit_readme_and_email_default_use_finsight(self):
        self.assertTrue(settings.DEFAULT_FROM_EMAIL.startswith("Finsight "))
        streamlit_src = (Path(settings.BASE_DIR) / "streamlit_app" / "app.py").read_text(encoding="utf-8")
        self.assertIn('page_title="Finsight analytics"', streamlit_src)
        self.assertIn("X-Finora-Service-Key", streamlit_src)  
        readme_first_line = (Path(settings.BASE_DIR) / "README.md").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(readme_first_line, "# Finsight – Personal Finance Management System")


class FinlyChatbotTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.fp = _make_user("user@example.com", "Priya")
        self.other, self.other_fp = _make_user("other@example.com", "Sam")
        self.url = reverse("finance:chatbot_api")
        self.cat = Category.objects.get(user=self.user, name="Groceries")
        self.other_cat = Category.objects.get(user=self.other, name="Groceries")

        Transaction.objects.create(
            user=self.user,
            finance_profile=self.fp,
            category=self.cat,
            kind=Kind.EXPENSE,
            amount=Decimal("1234.56"),
            date=date.today(),
            note="PRIVATE_NOTE_ALPHA",
        )
        Budget.objects.create(
            user=self.user,
            finance_profile=self.fp,
            name="Monthly",
            amount=Decimal("5000.00"),
            start_date=date.today().replace(day=1),
            end_date=date.today(),
            is_active=True,
        )
        Transaction.objects.create(
            user=self.other,
            finance_profile=self.other_fp,
            category=self.other_cat,
            kind=Kind.EXPENSE,
            amount=Decimal("9999.99"),
            date=date.today(),
            note="OTHER_USER_SECRET",
        )

    def _post(self, payload, client=None):
        c = client or self.client
        return c.post(self.url, data=payload, content_type="application/json")

    def test_requires_auth_post_and_csrf(self):
        self.assertEqual(self._post({"message": "hi"}).status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 405)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        resp = self._post({"message": "hi"}, client=csrf_client)
        self.assertEqual(resp.status_code, 403)

    @override_settings(GEMINI_API_KEY="test-key-secret-value")
    def test_validation_rejects_empty_too_long_and_bad_json(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url, data="not-json", content_type="application/json").status_code, 400)
        self.assertEqual(self._post({"message": "   "}).status_code, 400)
        self.assertEqual(self._post({"message": "x" * 1001}).status_code, 400)
        self.assertEqual(self._post({"message": "hello", "history": "bad"}).status_code, 400)

    @override_settings(GEMINI_API_KEY="")
    def test_missing_api_key_handled_gracefully(self):
        self.client.force_login(self.user)
        resp = self._post({"message": "What is the 50/30/20 rule?"})
        self.assertEqual(resp.status_code, 503)
        body = resp.json()
        self.assertIn("error", body)
        self.assertNotIn("Traceback", body["error"])

    @override_settings(GEMINI_API_KEY="super-secret-gemini-key", GEMINI_MODEL="gemini-3.5-flash-lite",
                       FINLY_CONTEXT_MODE="general", FINLY_PAID_SERVICES_CONFIRMED=False)
    @patch("apps.finance.services.chatbot.genai.Client")
    def test_general_mode_stateless_and_excludes_financial_records(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(output_text="The 50/30/20 rule splits income.")
        mock_client_cls.return_value = mock_client

        self.client.force_login(self.user)
        history = [{"role": "user", "text": f"q{i}"} for i in range(20)]
        resp = self._post({"message": "Explain 50/30/20", "history": history, "consent": True})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"reply": "The 50/30/20 rule splits income."})
        self.assertNotIn("super-secret-gemini-key", resp.content.decode())

        kwargs = mock_client.interactions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "gemini-3.5-flash-lite")
        self.assertIs(kwargs["store"], False)
        self.assertIn("You are Finly, the personal finance AI assistant integrated into Finsight.", kwargs["system_instruction"])
        self.assertIn("General Mode", kwargs["system_instruction"])
        self.assertNotIn("1,234.56", kwargs["system_instruction"])
        self.assertNotIn("PRIVATE_NOTE_ALPHA", kwargs["system_instruction"])
        self.assertNotIn("user@example.com", kwargs["system_instruction"])
        self.assertEqual(len(kwargs["input"]), MAX_HISTORY_ITEMS + 1)

    @override_settings(GEMINI_API_KEY="test-key", FINLY_CONTEXT_MODE="paid_user_context",
                       FINLY_PAID_SERVICES_CONFIRMED=False)
    @patch("apps.finance.services.chatbot.genai.Client")
    def test_paid_mode_without_confirmation_falls_back_to_general(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(output_text="General answer.")
        mock_client_cls.return_value = mock_client

        self.client.force_login(self.user)
        resp = self._post({"message": "How much did I spend?", "consent": True})
        self.assertEqual(resp.status_code, 200)
        sys_inst = mock_client.interactions.create.call_args.kwargs["system_instruction"]
        self.assertIn("General Mode", sys_inst)
        self.assertNotIn("1,234.56", sys_inst)

    @override_settings(GEMINI_API_KEY="test-key", FINLY_CONTEXT_MODE="paid_user_context",
                       FINLY_PAID_SERVICES_CONFIRMED=True)
    @patch("apps.finance.services.chatbot.genai.Client")
    def test_paid_mode_requires_consent_and_scopes_to_active_profile(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(output_text="You spent ₹1,234.56.")
        mock_client_cls.return_value = mock_client

        self.client.force_login(self.user)
        self._post({"message": "How much did I spend?", "consent": False})
        sys_no_consent = mock_client.interactions.create.call_args.kwargs["system_instruction"]
        self.assertIn("General Mode", sys_no_consent)
        self.assertNotIn("1,234.56", sys_no_consent)

        resp = self._post({"message": "How much did I spend?", "consent": True})
        self.assertEqual(resp.status_code, 200)
        sys_with_consent = mock_client.interactions.create.call_args.kwargs["system_instruction"]
        self.assertIn("Paid User-Context Mode", sys_with_consent)
        self.assertIn("1,234.56", sys_with_consent)
        self.assertNotIn("9,999.99", sys_with_consent)
        self.assertNotIn("PRIVATE_NOTE_ALPHA", sys_with_consent)
        self.assertNotIn("OTHER_USER_SECRET", sys_with_consent)
        self.assertNotIn("user@example.com", sys_with_consent)
        self.assertNotIn("Priya", sys_with_consent)

        second_fp = FinanceProfile.objects.create(user=self.user, name="Travel", currency="USD")
        self.user.profile.active_finance_profile = second_fp
        self.user.profile.save(update_fields=["active_finance_profile"])
        self._post({"message": "Travel summary?", "consent": True})
        sys_travel = mock_client.interactions.create.call_args.kwargs["system_instruction"]
        self.assertIn("Currency: USD", sys_travel)
        self.assertNotIn("1,234.56", sys_travel)

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("apps.finance.services.chatbot.genai.Client")
    def test_api_quota_and_errors_are_handled_safely(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = genai_errors.APIError(
            429, {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}}
        )
        mock_client_cls.return_value = mock_client

        self.client.force_login(self.user)
        resp = self._post({"message": "Hello"})
        self.assertEqual(resp.status_code, 429)
        self.assertIn("quota", resp.json()["error"].lower())

        mock_client.interactions.create.side_effect = RuntimeError("internal-secret-detail")
        resp2 = self._post({"message": "Hello"})
        self.assertEqual(resp2.status_code, 502)
        self.assertNotIn("internal-secret-detail", resp2.json()["error"])

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("apps.finance.services.chatbot.genai.Client")
    def test_rate_limit_blocks_excess_requests(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(output_text="Ok")
        mock_client_cls.return_value = mock_client

        self.client.force_login(self.user)
        for _ in range(20):
            self.assertEqual(self._post({"message": "Ping"}).status_code, 200)
        resp = self._post({"message": "Ping 21"})
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.json(), {"error": "rate_limited"})
