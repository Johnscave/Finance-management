from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.services import get_active_finance_profile
from apps.finance.models import Budget, Category, Transaction
from apps.finance.services.budgets import budget_status, prorated_budget
from apps.finance.services.periods import resolve_period

User = get_user_model()


def make_user(email):
    u = User.objects.create_user(email, "pw-Str0ng-123!", first_name=email.split("@")[0])
    return u, get_active_finance_profile(u)


class BootstrapTests(TestCase):
    def test_new_user_gets_profile_finance_profile_and_categories(self):
        u, fp = make_user("a@example.com")
        self.assertEqual(fp.name, "Personal")
        self.assertEqual(Category.objects.filter(user=u).count(), 12)


class IsolationTests(TestCase):
    def setUp(self):
        self.a, self.fa = make_user("a@example.com")
        self.b, self.fb = make_user("b@example.com")
        cat = Category.objects.get(user=self.b, name="Groceries")
        self.tx_b = Transaction.objects.create(user=self.b, finance_profile=self.fb, category=cat,
                                               kind="expense", amount=Decimal("10.00"), date=date(2026, 10, 1))

    def test_cannot_edit_or_delete_other_users_transaction(self):
        self.client.force_login(self.a)
        self.assertEqual(self.client.get(reverse("finance:transaction_edit", args=[self.tx_b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("finance:transaction_delete", args=[self.tx_b.pk])).status_code, 404)
        self.assertTrue(Transaction.objects.filter(pk=self.tx_b.pk).exists())

    def test_cannot_use_other_users_category(self):
        self.client.force_login(self.a)
        foreign = Category.objects.get(user=self.b, name="Groceries")
        r = self.client.post(reverse("finance:transaction_add"), {
            "kind": "expense", "category": foreign.pk, "amount": "5.00", "date": "2026-10-02"})
        self.assertEqual(r.status_code, 200)  # form re-rendered with an error
        self.assertFalse(Transaction.objects.filter(user=self.a).exists())

    def test_owner_cannot_be_spoofed(self):
        self.client.force_login(self.a)
        cat = Category.objects.get(user=self.a, name="Groceries")
        self.client.post(reverse("finance:transaction_add"), {
            "kind": "expense", "category": cat.pk, "amount": "5.00", "date": "2026-10-02", "user": self.b.pk})
        self.assertEqual(Transaction.objects.get().user, self.a)

    def test_anonymous_redirected(self):
        r = self.client.get(reverse("finance:dashboard"))
        self.assertEqual(r.status_code, 302)

    def test_notifications_are_private(self):
        self.client.force_login(self.a)
        self.client.post(reverse("finance:budget_add"), {
            "name": "Q4", "amount": "90000", "start_date": "2026-10-01", "end_date": "2026-12-31", "is_active": "on"})
        data = self.client.get(reverse("notifications:recent")).json()
        self.assertEqual(len(data["items"]), 1)
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(reverse("notifications:recent")).json()["items"], [])


class BudgetMathTests(TestCase):
    def setUp(self):
        self.u, self.fp = make_user("a@example.com")
        self.b = Budget.objects.create(user=self.u, finance_profile=self.fp, name="Oct",
                                       amount=Decimal("31000.00"), start_date=date(2026, 10, 1),
                                       end_date=date(2026, 10, 31))
        cat = Category.objects.get(user=self.u, name="Food / Drinks")
        Transaction.objects.create(user=self.u, finance_profile=self.fp, category=cat, kind="expense",
                                   amount=Decimal("5000.00"), date=date(2026, 10, 5))

    def test_status(self):
        s = budget_status(self.b, today=date(2026, 10, 10))
        self.assertEqual(s.spent, Decimal("5000.00"))
        self.assertEqual(s.remaining, Decimal("26000.00"))
        self.assertEqual(s.projected, Decimal("15500.00"))  
        self.assertEqual(s.risk, "low")

    def test_high_risk_when_pace_exceeds_budget(self):
        s = budget_status(self.b, today=date(2026, 10, 2))
        self.assertEqual(s.risk, "high")

    def test_prorating(self):
        self.assertEqual(prorated_budget(self.u, self.fp, date(2026, 10, 1), date(2026, 10, 10)),
                         Decimal("10000.00"))
        self.assertEqual(prorated_budget(self.u, self.fp, date(2026, 1, 1), date(2026, 12, 31)),
                         Decimal("31000.00"))

    def test_multi_month_budget_validation(self):
        self.client.force_login(self.u)
        r = self.client.post(reverse("finance:budget_add"), {
            "name": "Bad", "amount": "10", "start_date": "2026-12-31", "end_date": "2026-10-01"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Budget.objects.count(), 1)


class PeriodTests(TestCase):
    def test_weekly_starts_monday(self):
        p = resolve_period("weekly", date(2026, 10, 9))  # a Friday
        self.assertEqual((p.start, p.end), (date(2026, 10, 5), date(2026, 10, 11)))

    def test_bad_custom_falls_back_to_month(self):
        p = resolve_period("custom", date(2026, 10, 9), "2026-12-01", "2026-01-01")
        self.assertEqual(p.kind, "monthly")
