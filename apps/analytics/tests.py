import json
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import get_active_finance_profile
from apps.analytics.models import HandoffToken
from apps.analytics.services import handoff
from apps.finance.models import Category, Transaction

User = get_user_model()
KEY = {"HTTP_X_FINORA_SERVICE_KEY": settings.STREAMLIT_SERVICE_KEY}


class HandoffTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = User.objects.create_user("a@example.com", "pw-Str0ng-123!", first_name="A")
        self.b = User.objects.create_user("b@example.com", "pw-Str0ng-123!", first_name="B")
        self.fa, self.fb = get_active_finance_profile(self.a), get_active_finance_profile(self.b)
        for u, fp, note in [(self.a, self.fa, "mine"), (self.b, self.fb, "SECRET-B")]:
            Transaction.objects.create(user=u, finance_profile=fp, category=Category.objects.get(user=u, name="Groceries"),
                                       kind="expense", amount=Decimal("10.00"), date=timezone.localdate(), note=note)

    def exchange(self, code, **extra):
        return self.client.post(reverse("analytics:exchange"), json.dumps({"code": code}),
                                content_type="application/json", **extra)

    def test_full_flow_returns_only_own_data(self):
        code = handoff.issue_code(self.a, self.fa)
        r = self.exchange(code, **KEY)
        self.assertEqual(r.status_code, 200)
        tok = r.json()["access_token"]
        d = self.client.get(reverse("analytics:data"), HTTP_AUTHORIZATION=f"Bearer {tok}")
        self.assertEqual(d.status_code, 200)
        body = d.content.decode()
        self.assertEqual(len(d.json()["transactions"]), 1)
        self.assertNotIn("SECRET-B", body)
        self.assertEqual(d["Cache-Control"], "no-store")

    def test_code_is_single_use(self):
        code = handoff.issue_code(self.a, self.fa)
        self.assertEqual(self.exchange(code, **KEY).status_code, 200)
        self.assertEqual(self.exchange(code, **KEY).status_code, 401)

    def test_expired_code_rejected(self):
        code = handoff.issue_code(self.a, self.fa)
        HandoffToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.exchange(code, **KEY).status_code, 401)

    def test_service_key_required(self):
        code = handoff.issue_code(self.a, self.fa)
        self.assertEqual(self.exchange(code).status_code, 403)
        self.assertEqual(self.exchange(code, HTTP_X_FINORA_SERVICE_KEY="wrong").status_code, 403)

    def test_code_not_stored_in_plaintext(self):
        code = handoff.issue_code(self.a, self.fa)
        self.assertNotEqual(HandoffToken.objects.get().code_hash, code)

    def test_data_requires_valid_token(self):
        url = reverse("analytics:data")
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION="Bearer nonsense").status_code, 401)
        forged = signing.dumps({"u": self.a.pk, "p": self.fa.pk}, salt="some-other-salt")
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {forged}").status_code, 401)

    def test_token_cannot_point_at_someone_elses_profile(self):
        bad = signing.dumps({"u": self.a.pk, "p": self.fb.pk}, salt=handoff.SALT)   
        r = self.client.get(reverse("analytics:data"), HTTP_AUTHORIZATION=f"Bearer {bad}")
        self.assertEqual(r.status_code, 401)

    def test_query_params_cannot_select_another_user(self):
        tok = handoff.make_access_token(self.a, self.fa)
        r = self.client.get(reverse("analytics:data") + f"?user={self.b.pk}&profile={self.fb.pk}",
                            HTTP_AUTHORIZATION=f"Bearer {tok}")
        self.assertNotIn("SECRET-B", r.content.decode())

    def test_charts_page_requires_login_and_embeds_code(self):
        self.assertEqual(self.client.get(reverse("analytics:charts")).status_code, 302)
        self.client.force_login(self.a)
        r = self.client.get(reverse("analytics:charts"))
        self.assertContains(r, "handoff=")
        self.assertContains(r, reverse("analytics:open"))
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertEqual(HandoffToken.objects.filter(user=self.a).count(), 1)

    def test_open_new_tab_issues_fresh_independent_handoff(self):
        from urllib.parse import parse_qs, urlparse

        open_url = reverse("analytics:open")
        self.assertEqual(self.client.get(open_url).status_code, 302)
        self.assertIn("login", self.client.get(open_url)["Location"])

        self.client.force_login(self.a)
        charts_resp = self.client.get(reverse("analytics:charts"))
        self.assertEqual(charts_resp.status_code, 200)
        embedded_html = charts_resp.content.decode()
        marker = "handoff="
        start = embedded_html.index(marker) + len(marker)
        end = embedded_html.index("&", start)
        embed_code = embedded_html[start:end]

        open1 = self.client.get(open_url)
        self.assertEqual(open1.status_code, 302)
        self.assertEqual(open1["Cache-Control"], "no-store")
        u1 = urlparse(open1["Location"])
        self.assertNotIn("embed", parse_qs(u1.query))
        tab_code_1 = parse_qs(u1.query)["handoff"][0]

        open2 = self.client.get(open_url)
        self.assertEqual(open2.status_code, 302)
        tab_code_2 = parse_qs(urlparse(open2["Location"]).query)["handoff"][0]

        self.assertEqual(len({embed_code, tab_code_1, tab_code_2}), 3)

        self.assertEqual(self.exchange(embed_code, **KEY).status_code, 200)
        self.assertEqual(self.exchange(embed_code, **KEY).status_code, 401)
        r1 = self.exchange(tab_code_1, **KEY)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(self.exchange(tab_code_1, **KEY).status_code, 401)

        d = self.client.get(reverse("analytics:data"), HTTP_AUTHORIZATION=f"Bearer {r1.json()['access_token']}")
        self.assertEqual(d.status_code, 200)
        self.assertEqual(len(d.json()["transactions"]), 1)

        self.assertEqual(self.exchange(tab_code_2, **KEY).status_code, 200)
